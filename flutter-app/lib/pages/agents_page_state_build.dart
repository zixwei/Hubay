part of 'agents_page.dart';

mixin _AgentsBuildMixin on _AgentsPageStateCore {
  @override
  Widget build(BuildContext context) {
    final Agent? slot = _agentById(_mainSlotId);
    final Agent? open = _agentById(_openAgentId);
    final GroupChat? openChat = _openChat;
    return Padding(
      // 顶部收紧 (主人 2026-12-27: 顶部太高大片空): 纵向 md -> sm。
      padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm, vertical: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          if (widget.topBanner != null) ...<Widget>[
            widget.topBanner!,
            const SizedBox(height: AppSpacing.md),
          ],
          _buildProjectBar(context),
          const SizedBox(height: AppSpacing.sm),
          Expanded(
            child: LayoutBuilder(
              builder: (BuildContext context, BoxConstraints constraints) {
                final bool wide = constraints.maxWidth >= 980;
                final bool boardOpen = _boardVisibleOverride ?? wide;
                final double gap = kPaneGap;
                final double gaps = boardOpen ? gap * 2 : gap;
                final ({double contacts, double board}) defaults =
                    defaultPaneWidths(
                  totalWidth: constraints.maxWidth,
                  boardOpen: boardOpen,
                );
                final double defaultBoard = defaults.board;
                final double defaultContacts = defaults.contacts;
                final ({double contacts, double board}) paneWidths =
                    resolvePaneWidths(
                  totalWidth: constraints.maxWidth,
                  gaps: gaps,
                  boardOpen: boardOpen,
                  contactsOverride: _contactsWidthOverride,
                  boardOverride: _boardWidthOverride,
                  defaultContacts: defaultContacts,
                  defaultBoard: defaultBoard,
                );
                final double boardWidth = paneWidths.board;
                final double contactsWidth = paneWidths.contacts;
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    SizedBox(
                      width: contactsWidth,
                      child: GlassPanel(
                        solid: true,
                        padding: EdgeInsets.zero,
                        child: _buildContacts(
                          context,
                          slot,
                          boardOpen: boardOpen,
                          onToggleBoard: () => setState(
                              () => _boardVisibleOverride = !boardOpen),
                        ),
                      ),
                    ),
                    _PaneDivider(
                      width: gap,
                      onDrag: (double dx) => setState(() {
                        _contactsWidthOverride = clampPaneWidth(
                          desired: contactsWidth + dx,
                          maxWidth: kContactsMaxWidth,
                          totalWidth: constraints.maxWidth,
                          otherWidth: boardOpen ? boardWidth : 0,
                          gaps: gaps,
                        );
                      }),
                      onDragEnd: _persistPaneWidths,
                      onReset: () => setState(() {
                        _contactsWidthOverride = null;
                        _persistPaneWidths();
                      }),
                    ),
                    Expanded(
                      child: GlassPanel(
                        solid: true,
                        padding: EdgeInsets.zero,
                        child: openChat != null
                            ? GroupChatPane(
                                key: ValueKey<String>(openChat.chatId),
                                chat: openChat,
                                agents: _members,
                                vendorFor: _vendorFor,
                                refreshTick: _refreshTick,
                                fallbackPolling: _fallbackPolling,
                                onChanged: () =>
                                    unawaited(_refreshGroupChats()),
                                onDeleted: () {
                                  setState(() => _openChatId = null);
                                  unawaited(_refreshGroupChats());
                                },
                              )
                            : open == null
                            ? Center(
                                child: Text(
                                  tr('点左侧成员打开会话'),
                                      style: Theme.of(context)
                                          .textTheme
                                          .labelMedium,
                                ),
                              )
                            : _ConversationPane(
                                key: ValueKey<String>(open.agentId),
                                agent: open,
                                state: _stateOf(open),
                                role: _roleFor(open),
                                vendor: _vendorFor(open.agentId),
                                tasks: _tasks,
                                excludedTaskIds: _groupTaskIds,
                                refreshTick: _refreshTick,
                              ),
                      ),
                    ),
                    if (boardOpen) ...<Widget>[
                      _PaneDivider(
                        width: gap,
                        onDrag: (double dx) => setState(() {
                          _boardWidthOverride = clampPaneWidth(
                            desired: boardWidth - dx,
                            maxWidth: kBoardMaxWidth,
                            totalWidth: constraints.maxWidth,
                            otherWidth: contactsWidth,
                            gaps: gaps,
                          );
                        }),
                        onDragEnd: _persistPaneWidths,
                        onReset: () => setState(() {
                          _boardWidthOverride = null;
                          _persistPaneWidths();
                        }),
                      ),
                      SizedBox(
                        width: boardWidth,
                        child: GlassPanel(
                          solid: true,
                          padding: EdgeInsets.zero,
                          child: GlobalBoardPane(
                            tasks: _tasks,
                            refreshTick: _refreshTick,
                            project: _selectedProject,
                            projectAgents: _selectedProject == null
                                ? _members
                                : _members
                                    .where((Agent a) => _selectedProject!
                                        .memberAgentIds
                                        .contains(a.agentId))
                                    .toList(),
                            onTaskCreated: () => unawaited(_refresh()),
                            onRenameProject: _selectedProject == null
                                ? null
                                : () => _renameProject(_selectedProject!),
                            vendorFor: _vendorFor,
                            approvals: _approvals,
                            onOpenAgentChat: (Agent a) =>
                                _openAgent(a.agentId),
                            onClose: () =>
                                setState(() => _boardVisibleOverride = false),
                          ),
                        ),
                      ),
                    ],
                  ],
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}
