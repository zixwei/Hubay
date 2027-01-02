"""Size / redundancy guard (体积冗余查, docs/code-map.md).

Two ratchets, both only shrink:
1. Known giant files have line ceilings at their 2026-12-30
   actuals. Split PRs lower the ceiling in the same PR; never
   raise. New giant files (>4000 lines) outside the list fail,
   so bloat cannot move house silently.
2. Vendor logo assets are not redundant: every VENDOR_LOGOS
   asset exists, is registered in pubspec.yaml exactly once,
   no logo-*.png on disk is unregistered, no two assets share
   the same bytes (duplicate copy), and each asset stays under
   the size cap so the bundle cannot quietly fatten.

Run:  python -m pytest tests/test_size_redundancy_guard.py -q
"""
import hashlib
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")

# 2026-12-30 actuals; lower in split PRs, never raise.
LINE_CEILINGS = {
    # storage SCHEMA split (2027-01-01, wuse): SQL literal moved
    # verbatim to schema_part{1,2,3}.py, __init__ 1,783 -> 582.
    "fleet-kit/app/storage/__init__.py": 582,
    "fleet-kit/app/storage/schema_part1.py": 406,
    "fleet-kit/app/storage/schema_part2.py": 407,
    "fleet-kit/app/storage/schema_part3.py": 409,
    "fleet-kit/app/storage/schema.py": 627,
    "fleet-kit/app/main_middleware.py": 363,
    "fleet-kit/app/main_wiring.py": 321,
    "fleet-kit/app/main_startup.py": 237,
    "fleet-kit/app/main_handlers.py": 203,
    "fleet-kit/app/pwa_static/index.html": 146,
    "fleet-kit/app/pwa_static/app.css": 246,
    "fleet-kit/app/pwa_static/app1.js": 453,
    "fleet-kit/app/pwa_static/app2.js": 459,
    "flutter-app/test/approvals_page_stuck_test.dart": 614,
    "flutter-app/test/approvals_page_stuck_test_part1.dart": 371,
    "flutter-app/test/approvals_page_stuck_test_part2.dart": 410,
    "flutter-app/test/approvals_page_stuck_test_part3.dart": 289,
    "flutter-app/test/pages_smoke_test.dart": 792,
    "flutter-app/test/pages_smoke_test_part1.dart": 366,
    "flutter-app/test/pages_smoke_test_part2.dart": 368,
    "flutter-app/test/pages_smoke_test_part3.dart": 120,
    "flutter-app/test/connector_sync_pipeline_test.dart": 120,
    "flutter-app/test/connector_sync_pipeline_test_part1.dart": 491,
    "flutter-app/test/connector_sync_pipeline_test_part2.dart": 428,
    "flutter-app/test/connector_sync_pipeline_test_part3.dart": 411,
    "flutter-app/test/connector_sync_pipeline_test_part4.dart": 82,
    "flutter-app/test/group_chat_test.dart": 519,
    "flutter-app/test/group_chat_test_part1.dart": 348,
    "flutter-app/test/group_chat_test_part2.dart": 373,
    "flutter-app/test/group_chat_test_part3.dart": 92,
    "flutter-app/test/data_pay_probes_test.dart": 61,
    "flutter-app/test/data_pay_probes_test_part1.dart": 770,
    "flutter-app/test/data_pay_probes_test_part2.dart": 415,
    "flutter-app/test/data_pay_probes_test_part3.dart": 23,
    "flutter-app/test/account_profile_test.dart": 134,
    "flutter-app/test/account_profile_test_part1.dart": 692,
    "flutter-app/test/account_profile_test_part2.dart": 263,
    "flutter-app/test/fleet_board_views_test.dart": 105,
    "flutter-app/test/fleet_board_views_test_part1.dart": 370,
    "flutter-app/test/fleet_board_views_test_part2.dart": 556,
    "flutter-app/test/quota_display_test_matrix1.dart": 12,
    "flutter-app/test/quota_display_test_matrix1_part1.dart": 560,
    "flutter-app/test/quota_display_test_matrix1_part2.dart": 854,
    "flutter-app/test/quota_display_test_matrix1_part3.dart": 58,
    "flutter-app/test/quota_display_test_matrix2.dart": 12,
    "flutter-app/test/quota_display_test_matrix2_part1.dart": 352,
    "flutter-app/test/quota_display_test_matrix2_part2.dart": 653,
    "flutter-app/test/quota_display_test_matrix2_part3.dart": 260,
    "flutter-app/test/third_party_connectors_test_official.dart": 9,
    "flutter-app/test/third_party_connectors_test_official_part1.dart": 423,
    "flutter-app/test/third_party_connectors_test_official_part2.dart": 376,
    "flutter-app/test/third_party_connectors_test_official_part3.dart": 379,
    "flutter-app/test/third_party_connectors_test_official_part4.dart": 249,
    "flutter-app/test/third_party_connectors_test_matrix.dart": 9,
    "flutter-app/test/third_party_connectors_test_matrix_part1.dart": 611,
    "flutter-app/test/third_party_connectors_test_matrix_part2.dart": 552,
    "flutter-app/test/third_party_connectors_test_matrix_part3.dart": 375,
    "flutter-app/test/third_party_connectors_test_matrix_part4.dart": 98,
    "flutter-app/test/third_party_connectors_test_catalog.dart": 8,
    "flutter-app/test/third_party_connectors_test_catalog_part1.dart": 447,
    "flutter-app/test/third_party_connectors_test_catalog_part2.dart": 393,
    "flutter-app/test/third_party_connectors_test_catalog_part3.dart": 477,
    "flutter-app/test/third_party_connectors_test_batches.dart": 8,
    "flutter-app/test/third_party_connectors_test_batches_part1.dart": 389,
    "flutter-app/test/third_party_connectors_test_batches_part2.dart": 376,
    "flutter-app/test/third_party_connectors_test_batches_part3.dart": 310,
    "flutter-app/lib/main.dart": 66,
    "flutter-app/lib/main_part1.dart": 343,
    "flutter-app/lib/main_part2.dart": 678,
    "flutter-app/lib/main_part3.dart": 109,
    "flutter-app/lib/pages/task_detail_page.dart": 243,
    "flutter-app/lib/pages/task_detail_page_ext1.dart": 364,
    "flutter-app/lib/pages/task_detail_page_ext2.dart": 629,
    "flutter-app/lib/pages/task_detail_page_ext3.dart": 144,
    "flutter-app/lib/pages/memory_page.dart": 496,
    "flutter-app/lib/pages/memory_page_ext1.dart": 382,
    "flutter-app/lib/pages/memory_page_ext2.dart": 154,
    "flutter-app/lib/pages/skillpedia_page.dart": 16,
    "flutter-app/lib/pages/skillpedia_page_part1.dart": 624,
    "flutter-app/lib/pages/skillpedia_page_part2.dart": 380,
    "flutter-app/lib/core/data_pay_probes.dart": 11,
    "flutter-app/lib/core/data_pay_probes_part1.dart": 397,
    "flutter-app/lib/core/data_pay_probes_part2.dart": 360,
    "flutter-app/lib/core/data_pay_probes_part3.dart": 420,
    "flutter-app/lib/core/models_groups.dart": 383,
    "flutter-app/lib/core/models_groups_part2.dart": 357,
    "flutter-app/lib/core/models_groups_part3.dart": 434,
    "flutter-app/lib/pages/agents_page_dialogs.dart": 924,
    "flutter-app/lib/pages/agents_page_dialogs_ext1.dart": 231,
    "flutter-app/lib/pages/agents_page_conversation.dart": 578,
    "flutter-app/lib/pages/agents_page_conversation_ext1.dart": 371,
    "flutter-app/lib/pages/agents_page_conversation_ext2.dart": 189,
    "flutter-app/lib/main_shell.dart": 739,
    "flutter-app/lib/main_shell_ext1.dart": 410,
    "flutter-app/lib/main_shell_ext2.dart": 128,
    "flutter-app/lib/main_settings_panel.dart": 504,
    "flutter-app/lib/main_settings_panel_ext1.dart": 429,
    "flutter-app/lib/main_settings_panel_ext2.dart": 264,
    "fleet-kit/tests/connectors_batch1_comms_corpus.py": 24,
    "fleet-kit/tests/connectors_batch1_comms_corpus_part1.py": 393,
    "fleet-kit/tests/connectors_batch1_comms_corpus_part2.py": 443,
    "fleet-kit/tests/connectors_batch1_comms_corpus_part3.py": 388,
    "fleet-kit/tests/connectors_batch1_comms_corpus_part4.py": 342,
    "fleet-kit/tests/connectors_batch1_comms_corpus_part5.py": 158,
    "fleet-kit/tests/test_review_flow_card1.py": 28,
    "fleet-kit/tests/review_flow_card1_test_part1.py": 362,
    "fleet-kit/tests/review_flow_card1_test_part2.py": 343,
    "fleet-kit/tests/review_flow_card1_test_part3.py": 342,
    "fleet-kit/tests/review_flow_card1_test_part4.py": 344,
    "fleet-kit/tests/review_flow_card1_test_part5.py": 226,
    "fleet-kit/tests/connectors_batch1_comms_core.py": 33,
    "fleet-kit/tests/connectors_batch1_comms_core_part1.py": 347,
    "fleet-kit/tests/connectors_batch1_comms_core_part2.py": 421,
    "fleet-kit/tests/connectors_batch1_comms_core_part3.py": 439,
    "fleet-kit/tests/test_connectors_batch1_comms.py": 252,
    "fleet-kit/tests/connectors_batch1_comms_test_part1.py": 973,
    "fleet-kit/tests/test_chatgpt_codex_official_adapter.py": 30,
    "fleet-kit/tests/chatgpt_codex_official_adapter_test_part1.py": 365,
    "fleet-kit/tests/chatgpt_codex_official_adapter_test_part2.py": 343,
    "fleet-kit/tests/chatgpt_codex_official_adapter_test_part3.py": 389,
    "fleet-kit/tests/test_login_identity.py": 35,
    "fleet-kit/tests/login_identity_test_part1.py": 347,
    "fleet-kit/tests/login_identity_test_part2.py": 368,
    "fleet-kit/tests/login_identity_test_part3.py": 311,
    "fleet-kit/tests/test_yrqyzz_events_stream.py": 41,
    "fleet-kit/tests/yrqyzz_events_stream_test_part1.py": 379,
    "fleet-kit/tests/yrqyzz_events_stream_test_part2.py": 379,
    "fleet-kit/tests/yrqyzz_events_stream_test_part3.py": 239,
    "fleet-kit/app/observability/metrics.py": 45,
    "fleet-kit/app/observability/metrics_part1.py": 386,
    "fleet-kit/app/observability/metrics_part2.py": 381,
    "fleet-kit/app/observability/metrics_part3.py": 358,
    "fleet-kit/app/hub_restore_drill_verify.py": 38,
    "fleet-kit/app/hub_restore_drill_verify_part1.py": 384,
    "fleet-kit/app/hub_restore_drill_verify_part2.py": 347,
    "fleet-kit/app/hub_restore_drill_verify_part3.py": 384,
    "fleet-kit/app/e2e_sync.py": 84,
    "fleet-kit/app/e2e_sync_part1.py": 350,
    "fleet-kit/app/e2e_sync_part2.py": 380,
    "fleet-kit/app/e2e_sync_part3.py": 297,
    "fleet-kit/app/room_ops.py": 60,
    "fleet-kit/app/room_ops_part1.py": 350,
    "fleet-kit/app/room_ops_part2.py": 511,
    "fleet-kit/app/room_ops_part3.py": 175,
    "fleet-kit/tests/test_secret_vault.py": 37,
    "fleet-kit/tests/secret_vault_test_part1.py": 357,
    "fleet-kit/tests/secret_vault_test_part2.py": 344,
    "fleet-kit/tests/secret_vault_test_part3.py": 344,
    "fleet-kit/tests/secret_vault_test_part4.py": 252,
    "fleet-kit/tests/test_room_ops.py": 21,
    "fleet-kit/tests/room_ops_test_part1.py": 342,
    "fleet-kit/tests/room_ops_test_part2.py": 376,
    "fleet-kit/tests/room_ops_test_part3.py": 395,
    "fleet-kit/tests/room_ops_test_part4.py": 159,
    "fleet-kit/tests/test_group_chat.py": 67,
    "fleet-kit/tests/group_chat_test_part1.py": 356,
    "fleet-kit/tests/group_chat_test_part2.py": 346,
    "fleet-kit/tests/group_chat_test_part3.py": 413,
    "fleet-kit/tests/test_cue_webhook_receiver.py": 47,
    "fleet-kit/tests/cue_webhook_receiver_test_part1.py": 353,
    "fleet-kit/tests/cue_webhook_receiver_test_part2.py": 370,
    "fleet-kit/tests/cue_webhook_receiver_test_part3.py": 398,
    "fleet-kit/app/api_adapter.py": 70,
    "fleet-kit/app/api_adapter_part1.py": 371,
    "fleet-kit/app/api_adapter_part2.py": 342,
    "fleet-kit/app/api_adapter_part3.py": 512,
    "fleet-kit/app/memory_store.py": 66,
    "fleet-kit/app/memory_store_part1.py": 346,
    "fleet-kit/app/memory_store_part2.py": 340,
    "fleet-kit/app/memory_store_part3.py": 455,
    "fleet-kit/app/storage/pool.py": 65,
    "fleet-kit/app/storage/pool_part1.py": 600,
    "fleet-kit/app/storage/pool_part2.py": 385,
    "fleet-kit/app/storage/pool_part3.py": 218,
    "fleet-kit/scripts/gemini_bridge.py": 56,
    "fleet-kit/scripts/gemini_bridge_part1.py": 384,
    "fleet-kit/scripts/gemini_bridge_part2.py": 528,
    "fleet-kit/scripts/gemini_bridge_part3.py": 268,
    "octopus/proxy_pool.py": 49,
    "octopus/proxy_pool_part1.py": 341,
    "octopus/proxy_pool_part2.py": 383,
    "octopus/proxy_pool_part3.py": 438,
    "fleet-kit/app/remote_mcp.py": 57,
    "fleet-kit/app/remote_mcp_part1.py": 349,
    "fleet-kit/app/remote_mcp_part2.py": 665,
    "fleet-kit/app/remote_mcp_part3.py": 240,
    "fleet-kit/app/native_agents.py": 44,
    "fleet-kit/app/native_agents_part1.py": 379,
    "fleet-kit/app/native_agents_part2.py": 424,
    "fleet-kit/app/native_agents_part3.py": 429,
    "fleet-kit/app/native_agents_part4.py": 126,
    "flutter-app/lib/core/third_party_connectors.dart": 97,  # +6 store +6 verify part directives
    # agents_page split (2026-12-31): was one 2,614-line file;
    # facade+core in main, domain mixins in parts, only shrink.
    "flutter-app/lib/pages/agents_page_helpers.dart": 116,
    "flutter-app/lib/pages/agents_page_state_data.dart": 216,
    "flutter-app/lib/pages/agents_page_state_scope.dart": 308,
    "flutter-app/lib/pages/agents_page_state_status.dart": 366,
    "flutter-app/lib/pages/agents_page_state_ops.dart": 292,
    "flutter-app/lib/pages/agents_page_state_menu.dart": 317,
    "flutter-app/lib/pages/agents_page_state_build.dart": 179,
    "flutter-app/lib/pages/agents_page_state_bars.dart": 229,
    "flutter-app/lib/pages/agents_page_state_contacts.dart": 462,
    # fleet_board_pane split (2026-12-31): was one 2,270-line
    # file; facade+core in main, domain mixins/cards in parts,
    # only shrink.
    "flutter-app/lib/widgets/fleet_board_pane.dart": 350,
    "flutter-app/lib/widgets/fleet_board_pane_state_toolbar.dart": 259,
    "flutter-app/lib/widgets/fleet_board_pane_state_actions.dart": 369,
    "flutter-app/lib/widgets/fleet_board_pane_state_status.dart": 270,
    "flutter-app/lib/widgets/fleet_board_pane_state_columns.dart": 260,
    "flutter-app/lib/widgets/fleet_board_pane_card.dart": 295,
    "flutter-app/lib/widgets/fleet_board_pane_template_question.dart": 218,
    "flutter-app/lib/widgets/fleet_board_pane_acks.dart": 322,
    # approvals_page split (2026-12-31): was one 2,137-line file;
    # facade+core+build in main, domain mixins in parts, only shrink.
    "flutter-app/lib/pages/approvals_page.dart": 461,
    "flutter-app/lib/pages/approvals_page_load.dart": 226,
    "flutter-app/lib/pages/approvals_page_decide.dart": 393,
    "flutter-app/lib/pages/approvals_page_grants.dart": 230,
    "flutter-app/lib/pages/approvals_page_members.dart": 199,
    "flutter-app/lib/pages/approvals_page_perms.dart": 220,
    "flutter-app/lib/pages/approvals_page_dialogs.dart": 279,
    "flutter-app/lib/pages/approvals_page_card.dart": 294,
    # tasks_page split (2026-12-31): was one 2,029-line file;
    # facade+core+build in main, domain mixins/widgets in parts,
    # only shrink.
    "flutter-app/lib/pages/tasks_page.dart": 354,
    "flutter-app/lib/pages/tasks_page_load.dart": 109,
    "flutter-app/lib/pages/tasks_page_questions.dart": 153,
    "flutter-app/lib/pages/tasks_page_create.dart": 102,
    "flutter-app/lib/pages/tasks_page_fleet.dart": 336,
    "flutter-app/lib/pages/tasks_page_fleet_nav.dart": 179,
    "flutter-app/lib/pages/tasks_page_actions.dart": 194,
    "flutter-app/lib/pages/tasks_page_toolbar.dart": 125,
    "flutter-app/lib/pages/tasks_page_sections.dart": 182,
    "flutter-app/lib/pages/tasks_page_item.dart": 155,
    "flutter-app/lib/pages/tasks_page_dialog.dart": 282,
    # secrets_page split (2026-12-31): was one 1,932-line file;
    # facade+core+build in main, domain mixins in parts,
    # only shrink.
    "flutter-app/lib/pages/secrets_page.dart": 192,
    "flutter-app/lib/pages/secrets_page_load.dart": 92,
    "flutter-app/lib/pages/secrets_page_body.dart": 223,
    "flutter-app/lib/pages/secrets_page_smtp_card.dart": 127,
    "flutter-app/lib/pages/secrets_page_smtp_dialog.dart": 295,
    "flutter-app/lib/pages/secrets_page_card.dart": 201,
    "flutter-app/lib/pages/secrets_page_dialogs.dart": 290,
    "flutter-app/lib/pages/secrets_page_grants_actions.dart": 231,
    "flutter-app/lib/pages/secrets_page_temp_grants.dart": 165,
    "flutter-app/lib/pages/secrets_page_audit.dart": 210,
    # quota_display split (2026-12-31): was one 4,548-line file;
    # each piece only shrinks from here.
    "flutter-app/lib/core/quota_display.dart": 334,
    "flutter-app/lib/core/quota_display_fold.dart": 307,
    "flutter-app/lib/core/quota_display_segment.dart": 691,
    "flutter-app/lib/core/quota_display_stem.dart": 932,
    "flutter-app/lib/core/quota_display_descriptive.dart": 605,
    "flutter-app/lib/core/quota_display_binding.dart": 475,
    # quota tables split (2027-01-01 wuse): strip ranges verbatim
    # to quota_display_strip.dart; generated attested blob split
    # by generator into blob1/2/3, fold tables into facade+parts.
    "flutter-app/lib/core/quota_display_tables.dart": 505,
    "flutter-app/lib/core/quota_display_strip.dart": 720,
    "flutter-app/lib/core/quota_attested_tables.dart": 47,
    "flutter-app/lib/core/quota_attested_blob1.dart": 675,
    "flutter-app/lib/core/quota_attested_blob2.dart": 675,
    "flutter-app/lib/core/quota_attested_blob3.dart": 674,
    "flutter-app/lib/core/quota_fold_tables.dart": 21,
    "flutter-app/lib/core/quota_fold_nfkd.dart": 475,
    "flutter-app/lib/core/quota_fold_entities.dart": 568,
    # api_client split (2026-12-31): was one 2,991-line file;
    # each piece only shrinks from here.
    "flutter-app/lib/core/api_client.dart": 80,
    "flutter-app/lib/core/api_client_account.dart": 246,
    "flutter-app/lib/core/api_client_agents.dart": 394,
    "flutter-app/lib/core/api_client_core.dart": 539,
    "flutter-app/lib/core/api_client_fleet.dart": 284,
    "flutter-app/lib/core/api_client_groups.dart": 347,
    "flutter-app/lib/core/api_client_helpers.dart": 413,
    "flutter-app/lib/core/api_client_memories.dart": 200,
    "flutter-app/lib/core/api_client_models.dart": 58,
    "flutter-app/lib/core/api_client_skills.dart": 189,
    "flutter-app/lib/core/api_client_tasks.dart": 312,
    "flutter-app/lib/core/l10n_en.dart": 14,
    # test_connectors_batch1_comms split (2026-12-31): was one
    # 7,353-line file; each piece only shrinks from here.
    # polarity split (2026-12-31): was one 2,730-line file;
    # facade re-exports all names, each piece only shrinks.
    "fleet-kit/tests/connectors_batch1_comms_polarity.py": 160,
    "fleet-kit/tests/connectors_batch1_comms_polarity_scrub.py": 321,
    "fleet-kit/tests/connectors_batch1_comms_polarity_compose.py": 730,
    "fleet-kit/tests/connectors_batch1_comms_polarity_frame.py": 901,
    "fleet-kit/tests/connectors_batch1_comms_polarity_clause.py": 290,
    "fleet-kit/tests/connectors_batch1_comms_polarity_classes.py": 508,
    "fleet-kit/tests/connectors_batch1_comms_validate.py": 625,
    # plugins split (2026-12-31): was one 3,029-line module;
    # package facade re-exports all 123 names, each piece
    # only shrinks from here.
    "fleet-kit/app/plugins/__init__.py": 165,
    "fleet-kit/app/plugins/core.py": 157,
    "fleet-kit/app/plugins/labels.py": 595,
    "fleet-kit/app/plugins/strong.py": 665,
    "fleet-kit/app/plugins/scan.py": 812,
    "fleet-kit/app/plugins/manifest.py": 631,
    "fleet-kit/app/plugins/lifecycle.py": 247,
    # third_party_connectors_test split: was one 5,218-line file;
    # each piece only shrinks from here.
    # quota_display_test split: was one 4,516-line file;
    # each piece only shrinks from here.
    "flutter-app/test/quota_display_test_core.dart": 903,
    "flutter-app/test/quota_display_test_matrix3.dart": 933,
    # test_runway_midjourney_connector split: was one 5,108-line
    # file; each piece only shrinks from here. Second split
    # (2027-01-01): test bodies exec'd from runway_connector_test_*
    # parts, nodeids unchanged.
    "fleet-kit/tests/test_runway_midjourney_connector.py": 109,
    "fleet-kit/tests/runway_midjourney_doc.py": 447,
    "fleet-kit/tests/runway_midjourney_scan.py": 46,
    "fleet-kit/tests/runway_midjourney_scan_core.py": 158,
    "fleet-kit/tests/runway_midjourney_scan_grammar.py": 365,
    "fleet-kit/tests/runway_midjourney_scan_encoded.py": 226,
    "fleet-kit/tests/runway_midjourney_scan_binding.py": 339,
    "fleet-kit/tests/runway_midjourney_scan_views.py": 335,
    "fleet-kit/tests/runway_midjourney_scan_schema.py": 322,
    "fleet-kit/tests/runway_midjourney_scan_template.py": 189,
    "fleet-kit/tests/runway_connector_test_templates.py": 237,
    "fleet-kit/tests/runway_connector_test_matrix.py": 342,
    "fleet-kit/tests/runway_connector_test_attempt47.py": 284,
    "fleet-kit/tests/runway_connector_test_attempt48_49.py": 405,
    "fleet-kit/tests/runway_connector_test_attempt50_51.py": 266,
    "fleet-kit/tests/runway_connector_test_attempt52.py": 310,
    "fleet-kit/tests/runway_connector_test_attempt53_54.py": 473,
    "fleet-kit/tests/runway_connector_test_split_pins.py": 379,
    # third_party_connectors_store split: was one 2,835-line
    # file; each piece only shrinks from here.
    "flutter-app/lib/core/third_party_connectors_store.dart": 434,
    "flutter-app/lib/core/third_party_connectors_store_local.dart": 246,
    "flutter-app/lib/core/third_party_connectors_store_pending.dart": 616,
    "flutter-app/lib/core/third_party_connectors_store_cluster.dart": 464,
    "flutter-app/lib/core/third_party_connectors_store_execute.dart": 506,
    "flutter-app/lib/core/third_party_connectors_store_connect.dart": 355,
    "flutter-app/lib/core/third_party_connectors_store_save.dart": 406,
    # third_party_connectors_verify split: was one 2,491-line
    # part file; each piece only shrinks from here.
    "flutter-app/lib/core/third_party_connectors_verify.dart": 161,
    "flutter-app/lib/core/third_party_connectors_verify_comms_pay.dart": 341,
    "flutter-app/lib/core/third_party_connectors_verify_collab.dart": 290,
    "flutter-app/lib/core/third_party_connectors_verify_cloud.dart": 480,
    "flutter-app/lib/core/third_party_connectors_verify_bundle.dart": 152,
    "flutter-app/lib/core/third_party_connectors_verify_ai.dart": 189,
    "flutter-app/lib/core/third_party_connectors_verify_dispatch.dart": 884,
    # group_chat_pane split: was one 2,645-line file (#658 cut
    # dialogs part), dialogs part then split by domain; each
    # piece only shrinks from here.
    "flutter-app/lib/pages/group_chat_pane.dart": 354,
    "flutter-app/lib/pages/group_chat_pane_dialogs.dart": 822,
    "flutter-app/lib/pages/group_chat_pane_view.dart": 921,
    "flutter-app/lib/pages/group_chat_pane_entry.dart": 439,
    "flutter-app/lib/pages/group_chat_pane_actions.dart": 119,
    # agent_connect split (2026-12-31): was one 2,596-line
    # member-side script; facade execs part files into its
    # namespace (shared globals/monkeypatch/entry path kept),
    # each piece only shrinks from here.
    "fleet-kit/scripts/agent_connect.py": 238,
    "fleet-kit/scripts/agent_connect_core.py": 311,
    # auth_backoff sibling (#jty691): pure addition, existing
    # parts keep ceilings; watch shrank 464 -> 460 delegating
    # cmd_messages to the sibling's paged pull.
    "fleet-kit/scripts/agent_connect_auth_backoff.py": 221,
    "fleet-kit/scripts/agent_connect_redeem.py": 145,
    "fleet-kit/scripts/agent_connect_tasks.py": 323,
    "fleet-kit/scripts/agent_connect_watch.py": 460,
    "fleet-kit/scripts/agent_connect_files.py": 315,
    "fleet-kit/scripts/agent_connect_memory.py": 123,
    "fleet-kit/scripts/agent_connect_skills.py": 365,
    "fleet-kit/scripts/agent_connect_cli.py": 362,
    # retry sibling (#jty691): uncapped Retry-After/escalation,
    # pure addition, existing parts keep ceilings.
    "fleet-kit/scripts/agent_connect_retry.py": 204,
    # test_quota_sync split (2026-12-31): was one 2,475-line
    # file; facade execs quota_sync_* parts (no test_ prefix,
    # nodeids unchanged), each piece only shrinks from here.
    "fleet-kit/tests/test_quota_sync.py": 98,
    "fleet-kit/tests/quota_sync_core.py": 402,
    "fleet-kit/tests/quota_sync_v261.py": 640,
    "fleet-kit/tests/quota_sync_r30_r33.py": 442,
    "fleet-kit/tests/quota_sync_r34_r36.py": 425,
    "fleet-kit/tests/quota_sync_r37_split.py": 508,
    # connector_cloud_sync_test split: was one 2,435-line
    # file; each piece only shrinks from here.
    "flutter-app/test/connector_cloud_sync_test.dart": 22,
    "flutter-app/test/connector_cloud_sync_test_support.dart": 527,
    "flutter-app/test/connector_cloud_sync_test_basic.dart": 498,
    "flutter-app/test/connector_cloud_sync_test_r3.dart": 464,
    "flutter-app/test/connector_cloud_sync_test_r4.dart": 342,
    "flutter-app/test/connector_cloud_sync_test_r5_r6.dart": 611,
    # quota_sync.py split (2026-12-31): was one 2,323-line file;
    # facade execs quota_sync_* parts in app/ (payload copies
    # app/ recursively, .py kept), each piece only shrinks.
    "fleet-kit/app/quota_sync.py": 121,
    "fleet-kit/app/quota_sync_limits.py": 156,
    "fleet-kit/app/quota_sync_normalize.py": 325,
    "fleet-kit/app/quota_sync_variants.py": 233,
    "fleet-kit/app/quota_sync_shapes.py": 271,
    "fleet-kit/app/quota_sync_binding.py": 517,
    "fleet-kit/app/quota_sync_value.py": 211,
    "fleet-kit/app/quota_sync_write.py": 267,
    "fleet-kit/app/quota_sync_read.py": 273,
    # routers/tasks split (2026-12-31): was one 2,142-line file;
    # facade execs tasks_* parts in original order (route order/
    # monkeypatch surface kept), each piece only shrinks.
    "fleet-kit/app/routers/tasks.py": 83,
    "fleet-kit/app/routers/tasks_create.py": 435,
    "fleet-kit/app/routers/tasks_list.py": 185,
    "fleet-kit/app/routers/tasks_manage.py": 319,
    "fleet-kit/app/routers/tasks_timeline.py": 289,
    "fleet-kit/app/routers/tasks_dispatch.py": 244,
    "fleet-kit/app/routers/tasks_lifecycle.py": 168,
    "fleet-kit/app/routers/tasks_messages.py": 322,
    "fleet-kit/app/routers/tasks_artifacts.py": 154,
    # test_plugins_entry_gate split (2026-12-31): was one
    # 2,138-line file; facade execs plugins_entry_gate_* parts
    # (no test_ prefix, nodeids unchanged), only shrink.
    "fleet-kit/tests/test_plugins_entry_gate.py": 178,
    "fleet-kit/tests/plugins_entry_gate_rows1_19.py": 242,
    "fleet-kit/tests/plugins_entry_gate_rows20_38.py": 271,
    "fleet-kit/tests/plugins_entry_gate_rows39_50_extra.py": 385,
    "fleet-kit/tests/plugins_entry_gate_boundary_limitations.py": 118,
    "fleet-kit/tests/plugins_entry_gate_wuse_a.py": 413,
    "fleet-kit/tests/plugins_entry_gate_wuse_b_l09.py": 300,
    "fleet-kit/tests/plugins_entry_gate_wuse_l10_c.py": 267,
    # third_party_connectors_section split (2026-12-31): was one
    # 1,962-line file; each piece only shrinks from here.
    "flutter-app/lib/pages/third_party_connectors_section.dart": 273,
    "flutter-app/lib/pages/third_party_connectors_section_connect.dart": 248,
    "flutter-app/lib/pages/third_party_connectors_section_hub.dart": 83,
    "flutter-app/lib/pages/third_party_connectors_section_ui.dart": 130,
    "flutter-app/lib/pages/third_party_connectors_section_custom_ops.dart": 119,
    "flutter-app/lib/pages/third_party_connectors_section_card.dart": 188,
    "flutter-app/lib/pages/third_party_connectors_section_account.dart": 104,
    "flutter-app/lib/pages/third_party_connectors_section_dialog.dart": 297,
    "flutter-app/lib/pages/third_party_connectors_section_custom.dart": 341,
    "flutter-app/lib/pages/third_party_connectors_section_hub_rows.dart": 255,
    # test_agent_connect split (2026-12-31): was one 1,958-line
    # file; facade execs agent_connect_test_* parts (no test_
    # prefix, nodeids unchanged), each piece only shrinks.
    "fleet-kit/tests/test_agent_connect.py": 46,
    "fleet-kit/tests/agent_connect_test_inbox_dm.py": 210,
    "fleet-kit/tests/agent_connect_test_skills_install.py": 453,
    "fleet-kit/tests/agent_connect_test_files.py": 125,
    "fleet-kit/tests/agent_connect_test_request_retry.py": 126,
    "fleet-kit/tests/agent_connect_test_redeem.py": 178,
    "fleet-kit/tests/agent_connect_test_skills_sync.py": 154,
    "fleet-kit/tests/agent_connect_test_etag_paging.py": 222,
    "fleet-kit/tests/agent_connect_test_inbox_incremental.py": 467,
    "fleet-kit/tests/agent_connect_test_auth_backoff.py": 176,
    "fleet-kit/tests/agent_connect_test_retry.py": 241,
    # test_mcp_approval_tiers_regressions split (2027-01-01):
    # was one 1,697-line file; facade execs
    # mcp_approval_tiers_test_* parts (no test_ prefix, nodeids
    # unchanged), each piece only shrinks.
    "fleet-kit/tests/test_mcp_approval_tiers_regressions.py": 116,
    "fleet-kit/tests/mcp_approval_tiers_test_core.py": 351,
    "fleet-kit/tests/mcp_approval_tiers_test_f6r_payloads.py": 183,
    "fleet-kit/tests/mcp_approval_tiers_test_f6r_matrix.py": 271,
    "fleet-kit/tests/mcp_approval_tiers_test_f6r_blob_fleet.py": 394,
    "fleet-kit/tests/mcp_approval_tiers_test_round11_12.py": 405,
    # secret_vault.py split (2026-12-31): was one 1,889-line
    # file; facade execs secret_vault_* parts in app/ (payload
    # copies app/ recursively, .py kept), each piece only shrinks.
    "fleet-kit/app/secret_vault.py": 133,
    "fleet-kit/app/secret_vault_core.py": 380,
    "fleet-kit/app/secret_vault_metadata.py": 263,
    "fleet-kit/app/secret_vault_connector.py": 336,
    "fleet-kit/app/secret_vault_pair_write.py": 295,
    "fleet-kit/app/secret_vault_crud.py": 218,
    "fleet-kit/app/secret_vault_access.py": 145,
    "fleet-kit/app/secret_vault_audit.py": 144,
    # connector_sync_pipeline split (2026-12-31): was one
    # 1,844-line file; each piece only shrinks from here.
    "flutter-app/lib/core/connector_sync_pipeline.dart": 13,
    "flutter-app/lib/core/connector_sync_pipeline_models.dart": 300,
    "flutter-app/lib/core/connector_sync_pipeline_input.dart": 115,
    "flutter-app/lib/core/connector_sync_pipeline_actions.dart": 179,
    "flutter-app/lib/core/connector_sync_pipeline_helpers.dart": 223,
    "flutter-app/lib/core/connector_sync_pipeline_adjudicate.dart": 299,
    "flutter-app/lib/core/connector_sync_pipeline_repush.dart": 260,
    "flutter-app/lib/core/connector_sync_pipeline_no_intent.dart": 154,
    "flutter-app/lib/core/connector_sync_pipeline_veto.dart": 318,
    # popup.js split (2026-12-31): was one 1,799-line ES module;
    # facade keeps bind/init, domain modules share popup-core
    # state object, each piece only shrinks from here.
    "chrome-extension/popup.js": 208,
    "chrome-extension/popup-agents.js": 237,
    "chrome-extension/popup-approvals.js": 175,
    "chrome-extension/popup-connectors.js": 44,
    "chrome-extension/popup-conv.js": 168,
    "chrome-extension/popup-core.js": 190,
    "chrome-extension/popup-palette.js": 53,
    "chrome-extension/popup-realtime.js": 167,
    "chrome-extension/popup-settings.js": 173,
    "chrome-extension/popup-tasks.js": 129,
    "chrome-extension/popup-update.js": 151,
    "chrome-extension/popup-upload.js": 166,
    # group_collab.py split (2026-12-31): was one 1,836-line
    # file; facade execs group_collab_* parts in app/ (payload
    # copies app/ recursively, .py kept), each piece only shrinks.
    "fleet-kit/app/group_collab.py": 88,
    "fleet-kit/app/group_collab_core.py": 97,
    "fleet-kit/app/group_collab_context.py": 166,
    "fleet-kit/app/group_collab_plan.py": 245,
    "fleet-kit/app/group_collab_commander.py": 186,
    "fleet-kit/app/group_collab_create.py": 172,
    "fleet-kit/app/group_collab_outcomes.py": 240,
    "fleet-kit/app/group_collab_dispatch.py": 284,
    "fleet-kit/app/group_collab_recover.py": 125,
    "fleet-kit/app/group_collab_reconcile.py": 261,
    # board.py split (2027-01-01): was one 1,661-line file;
    # facade execs board_* mixin parts in octopus/fleet/
    # (payload copies octopus/ recursively, .py kept), each
    # piece only shrinks from here.
    "octopus/fleet/board.py": 124,
    "octopus/fleet/board_claim.py": 261,
    "octopus/fleet/board_core.py": 162,
    "octopus/fleet/board_lifecycle.py": 214,
    "octopus/fleet/board_questions.py": 233,
    "octopus/fleet/board_render.py": 54,
    "octopus/fleet/board_review.py": 266,
    "octopus/fleet/board_tasks.py": 180,
    "octopus/fleet/board_validate.py": 217,
    # workflows.py split (2026-12-31): was one 1,716-line
    # file; facade execs workflows_* parts in app/ (payload
    # copies app/ recursively, .py kept), each piece only shrinks.
    "fleet-kit/app/workflows.py": 94,
    "fleet-kit/app/workflows_core.py": 78,
    "fleet-kit/app/workflows_templates.py": 305,
    "fleet-kit/app/workflows_validate.py": 93,
    "fleet-kit/app/workflows_helpers.py": 200,
    "fleet-kit/app/workflows_public.py": 136,
    "fleet-kit/app/workflows_create.py": 150,
    "fleet-kit/app/workflows_advance.py": 185,
    "fleet-kit/app/workflows_evaluate.py": 175,
    "fleet-kit/app/workflows_review.py": 213,
    "fleet-kit/app/workflows_control.py": 116,
    # group_chats.py split (2027-01-01): was one 1,482-line file;
    # facade execs group_chats_* parts in app/ (payload copies
    # app/ recursively, .py kept), each piece only shrinks.
    "fleet-kit/app/group_chats.py": 131,
    "fleet-kit/app/group_chats_helpers.py": 107,
    "fleet-kit/app/group_chats_ack.py": 59,
    "fleet-kit/app/group_chats_views.py": 228,
    "fleet-kit/app/group_chats_chats.py": 311,
    "fleet-kit/app/group_chats_messages.py": 316,
    "fleet-kit/app/group_chats_timeline.py": 251,
    "fleet-kit/app/group_chats_handoff.py": 107,
    # oauth_hub.py split (2027-01-01): was one 1,417-line
    # file; facade execs oauth_hub_* parts in app/ (payload
    # copies app/ recursively, .py kept), each piece only shrinks.
    "fleet-kit/app/oauth_hub.py": 66,
    "fleet-kit/app/oauth_hub_core.py": 207,
    "fleet-kit/app/oauth_hub_keys.py": 59,
    "fleet-kit/app/oauth_hub_provider.py": 202,
    "fleet-kit/app/oauth_hub_flow.py": 202,
    "fleet-kit/app/oauth_hub_tokens.py": 91,
    "fleet-kit/app/oauth_hub_disconnect.py": 68,
    "fleet-kit/app/oauth_hub_refresh.py": 280,
    "fleet-kit/app/oauth_hub_switch.py": 176,
    "fleet-kit/app/oauth_hub_audit.py": 94,
}
# main.py has its own ceiling in test_main_route_inventory.py.
NEW_GIANT_LINE_LIMIT = 4000
SCAN_DIRS = ("fleet-kit/app", "flutter-app/lib")
SCAN_EXTS = (".py", ".dart")

LOGO_DIR = os.path.join(ROOT, "flutter-app", "assets", "vendor")
LOGO_SIZE_CAP_BYTES = 256 * 1024


def _lines(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in fh)


def test_giant_files_only_shrink():
    for rel, ceiling in LINE_CEILINGS.items():
        actual = _lines(os.path.join(ROOT, rel))
        assert actual <= ceiling, (
            f"{rel} grew to {actual} lines (ceiling {ceiling}); "
            "split it and lower the ceiling, never raise it")


def test_no_new_giant_files():
    known = set(LINE_CEILINGS) | {"fleet-kit/app/main.py"}
    offenders = []
    for scan in SCAN_DIRS:
        for base, _dirs, files in os.walk(os.path.join(ROOT, scan)):
            if "__pycache__" in base:
                continue
            for name in files:
                if not name.endswith(SCAN_EXTS):
                    continue
                path = os.path.join(base, name)
                rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
                if rel in known:
                    continue
                if _lines(path) > NEW_GIANT_LINE_LIMIT:
                    offenders.append(rel)
    assert not offenders, (
        f"new giant files over {NEW_GIANT_LINE_LIMIT} lines: "
        f"{offenders}; split before landing")


def _vendor_logo_assets():
    src = open(os.path.join(
        ROOT, "flutter-app", "lib", "core", "vendor_logos.dart"),
        encoding="utf-8").read()
    return re.findall(r"'(assets/vendor/logo-[^']+\.png)'", src)


def test_logo_assets_registered_once_and_not_redundant():
    declared = _vendor_logo_assets()
    assert declared, "VENDOR_LOGOS table not found"
    assert len(declared) == len(set(declared)), (
        "duplicate asset path in VENDOR_LOGOS")
    pubspec = open(os.path.join(ROOT, "flutter-app", "pubspec.yaml"),
                   encoding="utf-8").read()
    on_disk = sorted(
        "assets/vendor/" + name for name in os.listdir(LOGO_DIR)
        if name.startswith("logo-") and name.endswith(".png"))
    assert sorted(declared) == on_disk, (
        f"VENDOR_LOGOS {sorted(declared)} != assets on disk {on_disk}; "
        "table, files and pubspec must stay in sync (docs/code-map.md)")
    hashes = {}
    for rel in declared:
        assert pubspec.count(rel) == 1, (
            f"{rel} registered {pubspec.count(rel)} times in "
            "pubspec.yaml, want exactly once")
        path = os.path.join(ROOT, "flutter-app", rel)
        size = os.path.getsize(path)
        assert size <= LOGO_SIZE_CAP_BYTES, (
            f"{rel} is {size} bytes, over cap {LOGO_SIZE_CAP_BYTES}; "
            "compress the logo instead of fattening the bundle")
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        assert digest not in hashes, (
            f"{rel} duplicates bytes of {hashes.get(digest)}; "
            "one asset per vendor, no redundant copies")
        hashes[digest] = rel


def test_no_private_time_formatters_in_pages():
    """Time formatting single source: core/time_format.dart.

    Pages must not re-grow private _formatTime/_fmtTime/_fmtDate
    copies (docs/code-map.md section 2); import the shared core
    helpers instead.
    """
    pages = os.path.join(ROOT, "flutter-app", "lib", "pages")
    offenders = []
    for name in sorted(os.listdir(pages)):
        if not name.endswith(".dart"):
            continue
        src = open(os.path.join(pages, name), encoding="utf-8").read()
        if re.search(r"String _f(?:ormat|mt)(?:Time|Date|DateTime)\b", src):
            offenders.append(name)
    assert not offenders, (
        f"private time formatters back in pages {offenders}; "
        "use flutter-app/lib/core/time_format.dart")
