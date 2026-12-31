"""Octopus 插件生态第一期骨架: 打包格式 + 全生命周期。

打包格式对齐 Codex `.codex-plugin/plugin.json` 的字段习惯, Octopus
插件包在包根放 `.octopus-plugin/plugin.json`, 一份 manifest 声明
skills / MCP 服务器 / 应用连接器 / 钩子。Hub 只校验并记录 manifest
与生命周期状态 (安装/启用/停用/卸载/版本/更新检查), 不执行包内
任何内容: 钩子第一期只声明不激活, MCP command 只登记不拉起,
manifest 里的 URL 一律不抓取 (防 SSRF)。跨格式导入与市场是第三期。

风险由系统推导, 不信 manifest 自报: 声明了钩子或 MCP 本地 command
即 high, 安装须主人显式 acknowledge_risk, 且装完默认停用, 启用是
独立动作; ack 绑版本 + 规范化 manifest sha256 双绑, 任一变化须
重新 ack。降级默认拒绝, 显式 allow_downgrade 才放行。

校验判据 (格式白名单根修, 设计 v1-v2.3 定版): 拒绝只来自
(i) 字段格式违规, (ii) 精确凭据标签绑定字面值, (iii) 强形凭据
值。名字本身不是凭据值, 不识别英文语义变形。管线五步顺序固定:
原始层 (精确键 + 强形, 含剥离字段) -> 逐字段格式白名单 ->
白名单规范化 -> 结构复扫 (强形 + 精确标签绑定, 强/prose 两档)
-> 落库与回显 (sha 只基于规范化结果, 原始串永不落库)。未知
顶层字段忽略回 warnings (只回显合形字段名), 嵌套多余字段剥离。
描述性名字绑普通值、精确标签变形 (复数/leet/近义) 放行记已知
限制。读路径逐列格式复检, 坏行降级清空不回显、不 500, 行保留
可卸载。
"""

# Split move-only (2026-12-31): implementation lives in
# core/labels/strong/scan/manifest/lifecycle submodules;
# every original name is re-exported here so app.plugins
# import surface (incl. private names tests use) is unchanged.
from .core import (
    _TABLE,
    MAX_MANIFEST_BYTES,
    _MAX_DEPTH,
    _KNOWN_FIELDS,
    _SLUG,
    _TAG,
    _SEMVER,
    _ENV_NAME,
    _EMAIL,
    _HOOK_EVENTS,
    _AUTH_TYPES,
    _AUTHOR_FIELDS,
    _INTERFACE_TEXT,
    _MISSING,
    _BRAND_COLOR,
    _LICENSE_WORD,
    _WARN_NAME,
    _SHA256,
    _TIMESTAMP,
    PluginError,
    _RawInt,
    _RawFloat,
    loads_preserving_number_tokens,
    _now,
    _semver_key,
    _text,
)
from .labels import (
    _CONFUSABLES,
    _ZERO_WIDTH,
    _PEM_SEP,
    _PEM_RE,
    _PEM_PATTERN,
    _BEGIN_PATTERN,
    _contains_pem_header,
    _fold,
    _EXACT_LABELS,
)
from .strong import (
    _PREFIX_PATTERNS,
    _SK_PROSE,
    _SK_IDENT,
    _JWT,
    _USERINFO,
    _USERINFO_REL,
    _AUTH_SCHEME,
    _HEADER,
    _NAME,
    _ASSIGN,
    _FLAG,
    _PAIR,
    _B64_CANDIDATE,
    _HEX_CANDIDATE,
    _CARD_CANDIDATE,
    _SSN_SHAPE,
    _IBAN_CANDIDATE,
    _ENTROPY_CANDIDATE,
    _word_form,
    _ONSETS,
    _CODAS,
    _ordinary_form,
    _luhn_ok,
    _iban_ok,
    _COMMON_BIGRAMS,
    _COMMON_TRIGRAMS,
    _word_like,
    _high_entropy,
    _strong_value_shape,
    _decoded_candidates,
)
from .scan import (
    _QUERY_LABELS,
    _PLACEHOLDER_WORDS,
    _BRACKET_WORDS,
    _AUTH_SCHEMES,
    _SESSION_STEMS,
    _BOOL_WORDS,
    _refuse,
    _pct_decode,
    _pct_rounds,
    _norm_label,
    _label_over_encoded,
    _placeholder_inner_strong,
    _is_placeholder,
    _path_format_ok,
    _token_shape,
    _numeric_reject,
    _auth_value_reject,
    _session_value_reject,
    _bound_reject,
    _strong_placeholder,
    _contains_strong_placeholder,
    _judge_pair,
    _strong_scan,
    _PLACEHOLDER_TOKEN,
    _ASSIGN_RE,
    _FLAG_RE,
    _NAME_TOKEN,
    _clean_value,
    _binding_scan,
    _header_string_scan,
    _scan_text,
    _scan_shell,
    _scan_args,
    _scan_normalized,
    _raw_scan,
)
from .manifest import (
    _PARAM_NAME,
    _url_params_scan,
    _web_url,
    _safe_rel_path,
    _asset_ref,
    _validate_connectors,
    _field,
    _prose_text,
    _license_ok,
    _command_ok,
    _source_checked,
    _strong_form_name,
    _raw_token_extra,
    validate_manifest,
)
from .lifecycle import (
    ensure_table,
    _col_str,
    _view,
    _get,
    install,
    list_plugins,
    set_enabled,
    uninstall,
    update_check,
)
