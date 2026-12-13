import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Pdf
import QtCore
import QtQuick.Window
import AgileCode.Desktop 1.0

ApplicationWindow {
    id: root
    width: 1450; height: 940
    minimumWidth: 1050; minimumHeight: 740
    visible: true
    title: "AgileCode — Ticket workbench"
    font.family: "Sans Serif"
    property bool dark: true
    property color bg: dark ? "#101923" : "#f3f6f9"
    property color panel: dark ? "#16232f" : "#ffffff"
    property color borderColor: dark ? "#2c4152" : "#d9e2ea"
    property color ink: dark ? "#e3ebf3" : "#223647"
    property color muted: dark ? "#94aabe" : "#607789"
    property var tickets: []
    property var teams: []
    property var availableTools: []
    property var skills: []
    property var settings: ({})
    property var settingsSnapshots: ({})
    property var settingsEditorSnapshots: ({})
    property var settingsEditorValues: ({})
    property bool settingsEditorLoaded: false
    property bool settingsReloadRequested: false
    property string settingsReloadRequestId: ""
    property var providerPool: ({format_version: 1, default_provider_id: null, providers: []})
    property var generationRate: ({tokens_per_second: null, active: 0})
    property string generationRateRequestId: ""
    property var detail: ({})
    property bool ticketNoteBusy: false
    property var epicDetail: ({})
    property var epics: []
    property var pendingDeleteEpic: ({})
    property string epicDetailRequestId: ""
    property bool epicCreateBusy: false
    property bool epicDeleteBusy: false
    property bool epicEditing: false
    property bool ticketDescriptionExpanded: false
    property var expandedStepOutputs: ({})
    property var expandedStepDiffs: ({})
    property var pendingDeleteAttempt: ({})
    property var stepDiffCache: ({})
    property var stepDiffRequests: ({})
    property string projectPath: "Opening project…"
    property string selectedTicket: ""
    property string selectedSession: ""
    // Presentation-only drill-down within the Steps tab.
    property bool stepConversationOpen: false
    property real stepsScrollPosition: 0
    property var transcript: []
    property string conversationRequestId: ""
    property string conversationOlderRequestId: ""
    property bool conversationHasOlder: false
    property var fileList: []
    property var models: []
    property string statusMessage: "Starting headless engine…"
    property int currentPage: 0
    property bool engineReady: false
    property bool globalExecutionBusy: false
    property string pendingQuestion: ""
    property var pendingRestore: ({})
    property var pendingMerge: ({})
    property string selectedJob: ""
    property var discussions: []
    property var selectedDiscussion: ({})
    property var discussionTranscript: []
    property string discussionHistoryRequestId: ""
    readonly property bool discussionBusy: !!activeConversationTurns[selectedDiscussion.session_id || ""] || hasConversationRequest("discuss", selectedDiscussion.id || "")
    property string pendingSourceDiscussion: ""
    property string pendingSourceDiscussionTitle: ""
    property string pendingDraftTitle: ""
    property string pendingDraftDescription: ""
    property bool ticketDraftBusy: false
    property string ticketDraftRequestId: ""
    property var pmState: ({status: "paused", goals: [], plan: [], current_activity: "Idle"})
    readonly property var checkpointOptions: [
        {id: "SRR", name: "System Requirements Review (SRR)"},
        {id: "PDR", name: "Preliminary Design Review (PDR)"},
        {id: "CDR", name: "Critical Design Review (CDR)"},
        {id: "TRR", name: "Test Readiness Review (TRR)"},
        {id: "SAR", name: "System Acceptance Review"}
    ]
    property var pmSelectedCheckpoints: []
    property var checkpointSlides: []
    property string checkpointPdfUrl: ""
    property int checkpointSlideIndex: 0
    property bool checkpointDecisionBusy: false
    property var pmSettings: ({mode: "restricted", provider_id: null, max_concurrent_tickets: 4, wait_for_current_tickets: false, answer_ticket_questions: true, uncertainty: "continue", allow_archive: false, allow_delete: false})
    property var pmTranscript: []
    property string pmConversationRequestId: ""
    property string pmConversationOlderRequestId: ""
    property bool pmConversationHasOlder: false
    property var pmProfiles: []
    property var pmProfileSkillIds: []
    property var pmProjectSkillIds: []
    property string pmEditingProfileId: ""
    property var pmExpectedProfile: null
    property bool pmProfileEditorLoaded: false
    property bool pmCreatingProfile: false
    readonly property bool pmProfileEditable: pmCreatingProfile || (!!pmExpectedProfile && !pmExpectedProfile.builtin)
    property string pmPendingProfileId: ""
    property string pmLoadedSettingsJson: ""
    property string pmLoadedProfilesJson: ""
    property var activeConversationTurns: ({})
    property var invalidatedConversationTurns: ({})
    property var conversationActivityRevisions: ({})
    readonly property bool pmBusy: !!activeConversationTurns["project-manager"] ||
        (pmState.status === "running" && hasConversationRequest("pm_message", ""))
    // Submission state is shared by all role-specific composers. The backend
    // receipt is authoritative; pending rows never become saved history here.
    property var conversationSubmissions: []
    // Display-only provenance: store identifiers of messages sent from a GUI
    // composer, never their text. The model's "user" role is not authorship.
    property string authoredInputIdsJson: "{}"
    property var authoredInputIds: ({})
    onAuthoredInputIdsJsonChanged: {
        try {
            var decoded = JSON.parse(authoredInputIdsJson || "{}");
            authoredInputIds = decoded && typeof decoded === "object" && !Array.isArray(decoded)
                               ? decoded : ({});
        } catch (error) { authoredInputIds = ({}); }
    }
    Settings {
        category: "ConversationDisplay"
        property alias locallyAuthoredIds: root.authoredInputIdsJson
    }
    // Only board-panel presentation preferences are stored here. PM execution
    // state and conversation history continue to be owned by the backend.
    property bool pmPanelExpanded: false
    property int pmPanelHeight: 320
    property bool pmPanelLarge: false
    property bool inspectorWide: false
    Settings {
        category: "BoardProjectManagerPanel"
        property alias expanded: root.pmPanelExpanded
        property alias expandedHeight: root.pmPanelHeight
    }
    property string pmPendingMessageDeletionId: ""
    property bool closingConfirmed: false
    property var states: ["Backlog", "Ready", "In Progress", "Done", "Cancelled"]
    property bool cancelledColumnCollapsed: false
    Settings {
        category: "TicketBoard"
        property alias collapsedCancelled: root.cancelledColumnCollapsed
    }
    color: bg
    palette.window: panel
    palette.base: dark ? "#101c27" : "#ffffff"
    palette.text: ink
    palette.windowText: ink
    palette.button: dark ? "#243744" : "#e7eef4"
    palette.buttonText: ink
    palette.highlight: "#406959"
    palette.highlightedText: "#ffffff"

    MarkdownPresentation { id: markdownPresentation }

    function request(action, data) { return backend.dispatch(action, JSON.stringify(data || {})); }
    function copyValue(value) { return JSON.parse(JSON.stringify(value)); }
    function hasConversationRequest(action, target) {
        return conversationSubmissions.some(function(item) { return item.action === action &&
            item.targetId === target && !item.responded; });
    }
    function rememberInvalidatedTurn(session, turnId) {
        if (!session || !turnId) return;
        var invalidated = Object.assign({}, invalidatedConversationTurns);
        invalidated[session + ":" + turnId] = true;
        invalidatedConversationTurns = invalidated;
    }
    function conversationForSession(session) {
        if (session === "project-manager") return pmView;
        if (session && session === selectedSession) return conversationView;
        if (session && session === discussionView.sessionId) return discussionView;
        return null;
    }
    function invalidateConversationPresentation(session) {
        var view = conversationForSession(session);
        var turn = activeConversationTurns[session] || (view ? (view.liveTurnId || view.processingTurnId) : "") || "";
        rememberInvalidatedTurn(session, turn);
        if (view) view.invalidateTurn(turn);
    }
    function stopConversation(action, payload, session) {
        invalidateConversationPresentation(session);
        return request(action, payload);
    }
    function setConversationTurn(session, turnId, active, revision) {
        if (!session || !turnId) return;
        var priorRevision = conversationActivityRevisions[session];
        if (revision === undefined) revision = (priorRevision || 0) + 1;
        if (priorRevision !== undefined && revision < priorRevision) return;
        var updated = Object.assign({}, activeConversationTurns);
        if (active) updated[session] = turnId;
        else if (updated[session] === turnId) delete updated[session];
        activeConversationTurns = updated;
        var revisions = Object.assign({}, conversationActivityRevisions);
        revisions[session] = revision;
        conversationActivityRevisions = revisions;
    }
    function applyConversationActivity(data) {
        if (!data || !data.active_conversations) return;
        var activity = data.active_conversations;
        var incomingRevisions = data.conversation_activity_revisions || ({});
        var updated = Object.assign({}, activeConversationTurns);
        var revisions = Object.assign({}, conversationActivityRevisions);
        // Compare whole-turn revisions, including finished sessions: a delayed
        // initial snapshot must never undo a newer start or stop event.
        var sessions = Object.assign({}, activity, incomingRevisions);
        Object.keys(sessions).forEach(function(session) {
            var revision = incomingRevisions[session] || 0;
            if (revisions[session] !== undefined && revision < revisions[session]) return;
            if (activity[session]) updated[session] = activity[session];
            else delete updated[session];
            revisions[session] = revision;
        });
        activeConversationTurns = updated;
        conversationActivityRevisions = revisions;
    }
    function submissionComposer(action) {
        return action === "pm_message" ? pmInput : (action === "discuss" ? discussionInput : ticketCorrectionInput);
    }
    function submissionTargetIsCurrent(item) {
        return item.action === "pm_message" ||
            (item.action === "discuss" ? selectedDiscussion.id === item.targetId : selectedTicket === item.targetId);
    }
    function submissionsFor(session) {
        return conversationSubmissions.filter(function(item) { return item.sessionId === session && !item.recorded && !item.restored; });
    }
    function rememberAuthoredInput(session, inputId) {
        if (!session || !inputId) return;
        // Project and session scope prevent unrelated conversations from
        // sharing display provenance. Content never enters this setting.
        var key = JSON.stringify([projectPath, session, inputId]);
        if (authoredInputIds[key]) return;
        var updated = Object.assign({}, authoredInputIds);
        updated[key] = true;
        authoredInputIdsJson = JSON.stringify(updated);
    }
    function submitConversation(action, payload, composer, session, target) {
        var original = composer.text;
        payload.text = original.trim();
        if (!payload.text) return;
        // Retry an untouched restored draft with its original input identity.
        // A fresh command ID still isolates out-of-order response envelopes.
        var retry = conversationSubmissions.find(function(item) { return item.action === action &&
            item.targetId === (target || "") && item.sessionId === session && item.restored &&
            !item.accepted && item.originalText === original && item.restoredRevision === composer.draftRevision; });
        if (retry) payload.request_id = retry.requestId;
        var view = action === "pm_message" ? pmView : (action === "discuss" ? discussionView : conversationView);
        // Invalidate the presentation synchronously with Send, before queued
        // engine events or old network packets can arrive on the Qt thread.
        invalidateConversationPresentation(session);
        var identity = request(action, payload);
        rememberAuthoredInput(session, retry ? retry.requestId : identity);
        composer.clear();
        var pending = conversationSubmissions.filter(function(item) { return !retry || item.requestId !== retry.requestId; });
        pending.push({requestId: retry ? retry.requestId : identity, commandId: identity,
            action: action, targetId: target || "", sessionId: session,
            text: payload.text, originalText: original, status: "sending", messageId: "",
            clearedRevision: composer.draftRevision, restoredRevision: -1,
            accepted: false, recorded: false, restored: false, responded: false});
        conversationSubmissions = pending;
        if (view.sessionId === session) view.jumpToTail();
        return identity;
    }
    function acceptConversationInput(receipt, session) {
        if (!receipt || !receipt.input_id || !conversationSubmissions.some(function(item) { return item.requestId === receipt.input_id; })) return;
        conversationSubmissions = conversationSubmissions.map(function(item) {
            if (item.requestId !== receipt.input_id) return item;
            // A delayed receipt may follow a transport error. Withdraw only an
            // untouched restored draft, never text the user has edited since.
            var composer = submissionComposer(item.action);
            if (item.restored && submissionTargetIsCurrent(item) &&
                    composer.draftRevision === item.restoredRevision && composer.text === item.originalText)
                composer.clear();
            return Object.assign({}, item, {accepted: true, restored: false, status: "queued",
                sessionId: receipt.session_id || session || item.sessionId,
                messageId: receipt.message_id || item.messageId});
        });
        reconcileConversationInputs();
    }
    function reconcileConversationInputs() {
        if (!conversationSubmissions.length) return;
        var changed = false;
        var updated = conversationSubmissions.map(function(item) {
            var history = item.sessionId === "project-manager" ? pmTranscript :
                (item.sessionId === selectedSession ? transcript :
                 (item.sessionId === selectedDiscussion.session_id ? discussionTranscript : []));
            var saved = history.find(function(record) { return record.body && record.body.role === "user" &&
                ((item.messageId && record.id === item.messageId) || record.request_id === item.requestId); });
            if (!saved || (item.recorded && item.accepted)) return item;
            changed = true;
            var composer = submissionComposer(item.action);
            if (item.restored && submissionTargetIsCurrent(item) &&
                    composer.draftRevision === item.restoredRevision && composer.text === item.originalText)
                composer.clear();
            return Object.assign({}, item, {accepted: true, recorded: true, restored: false,
                messageId: saved.id, status: saved.partial ? "queued" : "accepted"});
        });
        // Once both history and the command have settled, no local row or
        // restoration state is needed. Late receipts cannot recreate a row.
        var retained = updated.filter(function(item) { return !(item.recorded && item.responded); });
        if (changed || retained.length !== conversationSubmissions.length) conversationSubmissions = retained;
    }
    function settleConversationSubmission(identity, envelope) {
        if (!conversationSubmissions.some(function(item) { return item.commandId === identity; })) return;
        if (envelope.input || (envelope.data && envelope.data.input))
            acceptConversationInput(envelope.input || envelope.data.input);
        conversationSubmissions = conversationSubmissions.map(function(item) {
            if (item.commandId !== identity) return item;
            var updated = Object.assign({}, item, {responded: true});
            if (envelope.ok || item.accepted) {
                updated.accepted = true;
                updated.status = "queued";
                return updated;
            }
            updated.status = envelope.input_status === "unknown" ? "unknown" : "failed";
            var composer = submissionComposer(item.action);
            if (updated.status === "failed" && submissionTargetIsCurrent(item) && composer.text.length === 0 &&
                    composer.draftRevision === item.clearedRevision) {
                composer.text = item.originalText;
                updated.restored = true;
                updated.restoredRevision = composer.draftRevision;
            }
            return updated;
        });
        reconcileConversationInputs();
    }
    function restoreConversationDraft(identity) {
        conversationSubmissions = conversationSubmissions.map(function(item) {
            if (item.requestId !== identity || item.accepted || ["failed", "unknown"].indexOf(item.status) < 0) return item;
            var composer = submissionComposer(item.action);
            if (!submissionTargetIsCurrent(item) || composer.text.length > 0) {
                statusMessage = "Keep or send your current draft before restoring this message.";
                return item;
            }
            composer.text = item.originalText;
            composer.forceActiveFocus();
            return Object.assign({}, item, {restored: true, restoredRevision: composer.draftRevision});
        });
    }
    onPmTranscriptChanged: reconcileConversationInputs()
    onTranscriptChanged: reconcileConversationInputs()
    onDiscussionTranscriptChanged: reconcileConversationInputs()
    function saveSettingsDraft(updated, scope, snapshots, defaultFields) {
        if (!snapshots || !snapshots[scope]) {
            statusMessage = "Settings have not loaded. Reload the settings before saving.";
            return;
        }
        var payload = {settings: updated, scope: scope, expected: copyValue(snapshots[scope])};
        if (scope === "global")
            payload.default_fields = defaultFields || Object.keys(updated);
        request("settings", payload);
    }
    function resetSettings() {
        if (!settingsEditorSnapshots.project) {
            statusMessage = "Settings have not loaded. Reload the settings before resetting.";
            return;
        }
        request("reset_settings", {expected: copyValue(settingsEditorSnapshots.project)});
    }
    function validTeams() { return teams.filter(function(item) { return item.team !== undefined; }); }
    function teamEntry(teamRef) {
        var entries = validTeams();
        for (var i = 0; i < entries.length; ++i)
            if (entries[i].ref === teamRef) return entries[i].team;
        return null;
    }
    function teamDisplay(teamRef) {
        var team = teamEntry(teamRef);
        return team ? team.name : (teamRef || "Unknown team");
    }
    function processDisplay(teamRef, processId) {
        var team = teamEntry(teamRef);
        if (team) {
            for (var i = 0; i < team.processes.length; ++i)
                if (team.processes[i].id === processId) return team.processes[i].name;
        }
        return processId || "Unknown process";
    }
    function providerEntries() { return providerPool && providerPool.providers ? providerPool.providers : []; }
    function defaultProviderEntry() {
        var entries = providerEntries();
        for (var i = 0; i < entries.length; ++i)
            if (entries[i].id === providerPool.default_provider_id) return entries[i];
        return null;
    }
    function providerChoiceLabels() {
        var def = defaultProviderEntry();
        var labels = ["Default" + (def ? " — " + def.name : " (none)")];
        providerEntries().forEach(function(provider) {
            var model = provider.profile && provider.profile.model ? " · " + provider.profile.model : "";
            labels.push(provider.name + model);
        });
        return labels;
    }
    function providerChoiceId(index) {
        var entries = providerEntries();
        return index > 0 && index - 1 < entries.length ? entries[index - 1].id : null;
    }
    function providerChoiceIndex(providerId) {
        if (!providerId) return 0;
        var entries = providerEntries();
        for (var i = 0; i < entries.length; ++i)
            if (entries[i].id === providerId) return i + 1;
        return 0;
    }
    function providerDisplay(providerId) {
        var entries = providerEntries();
        if (!providerId) {
            var def = defaultProviderEntry();
            return def ? "Default — " + def.name : "Default provider";
        }
        for (var i = 0; i < entries.length; ++i)
            if (entries[i].id === providerId) return entries[i].name;
        return providerId;
    }
    function refreshDiscussions() {
        if (engineReady) request("discussion_list", {archived: showArchivedDiscussions.checked});
    }
    function selectDiscussion(discussion) {
        selectedDiscussion = discussion || ({});
        discussionTranscript = [];
        discussionHistoryRequestId = "";
        discussionView.resetLive();
        discussionView.sessionId = discussion && discussion.id ? discussion.session_id : "";
        if (discussion && discussion.id)
            discussionHistoryRequestId = request("discussion_history", {discussion: discussion.id});
    }
    function prepareNewTicket(sourceDiscussion, sourceTitle, draftTitle, draftDescription) {
        pendingSourceDiscussion = sourceDiscussion || "";
        pendingSourceDiscussionTitle = sourceTitle || "";
        pendingDraftTitle = draftTitle || "";
        pendingDraftDescription = draftDescription || "";
        newTicketDialog.open();
    }
    function filtered(state) {
        var term = searchField.text.toLowerCase();
        return tickets.filter(function(ticket) {
            return ticket.state === state && !!ticket.archived === showArchived.checked &&
                (ticket.title.toLowerCase().indexOf(term) >= 0 || ticket.key.toLowerCase().indexOf(term) >= 0);
        });
    }
    function openEpic(identity) {
        epicDetailRequestId = request("epic_detail", {epic_id: identity});
    }
    function loadEpicEditor() {
        if (!epicDetail.epic) return;
        epicTitleField.text = epicDetail.epic.title || "";
        epicDescriptionField.text = epicDetail.epic.description || "";
        epicCriteriaField.text = epicDetail.epic.completion_criteria || "";
        epicStatusField.currentIndex = Math.max(0, ["Active", "Completed", "Archived"].indexOf(epicDetail.epic.status));
    }
    function openTicket(identity) { if (selectedTicket !== identity) { ticketNoteInput.clear(); ticketDescriptionExpanded = false; detail = ({}); expandedStepOutputs = ({}); expandedStepDiffs = ({}); stepDiffCache = ({}); stepDiffRequests = ({}); selectedSession = ""; stepConversationOpen = false; stepsScrollPosition = 0; transcript = []; conversationRequestId = ""; conversationOlderRequestId = ""; conversationHasOlder = false; fileList = []; selectedJob = ""; } selectedTicket = identity; request("detail", {ticket: identity}); inspector.open(); }
    function toggleStepDiff(identity) {
        var updated = Object.assign({}, expandedStepDiffs);
        updated[identity] = updated[identity] !== true;
        expandedStepDiffs = updated;
        var cached = stepDiffCache[identity];
        if (!updated[identity] || (cached && !cached.error)) return;
        var nextCache = Object.assign({}, stepDiffCache);
        nextCache[identity] = {loading: true, changed: false, text: "", error: ""};
        stepDiffCache = nextCache;
        var requestId = request("step_diff", {ticket: selectedTicket, attempt: identity});
        var requests = Object.assign({}, stepDiffRequests);
        requests[requestId] = {ticket: selectedTicket, attempt: identity};
        stepDiffRequests = requests;
    }
    function refresh() { if (engineReady) { request("board", {archived: showArchived.checked}); if (selectedTicket) request("detail", {ticket: selectedTicket}); } }
    function selectSession(identity) {
        if (!stepConversationOpen && stepAttemptsList.visible)
            stepsScrollPosition = stepAttemptsList.contentY;
        transcript = [];
        selectedSession = identity;
        conversationRequestId = "";
        conversationOlderRequestId = "";
        conversationHasOlder = false;
        conversationView.resetLive();
        loadConversation();
        inspectTabs.currentIndex = 1;
        stepConversationOpen = true;
    }
    function showStepsList() {
        stepConversationOpen = false;
        // Keep the existing step list and expanded output/diff views alive.
        Qt.callLater(function() {
            if (stepConversationOpen || !inspector.opened || inspectTabs.currentIndex !== 1) return;
            var top = stepAttemptsList.originY;
            var bottom = top + Math.max(0, stepAttemptsList.contentHeight - stepAttemptsList.height);
            stepAttemptsList.contentY = Math.max(top, Math.min(bottom, stepsScrollPosition));
        });
    }
    function mergeConversationRows(existing, incoming) {
        var byId = ({});
        existing.forEach(function(row) { byId[row.id || String(row.seq)] = row; });
        incoming.forEach(function(row) { byId[row.id || String(row.seq)] = row; });
        var merged = Object.keys(byId).map(function(key) { return byId[key]; }).sort(function(a, b) { return a.seq - b.seq; });
        // Saved records are immutable. Don't trigger a ListView reconciliation
        // if this history refresh contains nothing new.
        if (merged.length === existing.length &&
                merged.every(function(row, i) {
                    return row.id === existing[i].id && !!row.partial === !!existing[i].partial;
                }))
            return existing;
        return merged;
    }
    function loadConversation() {
        if (!selectedSession) return;
        conversationRequestId = request("conversation", {session: selectedSession, before: null});
    }
    function loadOlderConversation() {
        if (!selectedSession || transcript.length === 0 || !conversationHasOlder || conversationOlderRequestId.length > 0) return;
        conversationOlderRequestId = request("conversation", {session: selectedSession, before: transcript[0].seq});
    }
    function loadPMConversation() {
        pmConversationRequestId = request("conversation", {session: "project-manager", before: null});
    }
    function loadOlderPMConversation() {
        if (!pmConversationHasOlder || pmTranscript.length === 0 || pmConversationOlderRequestId.length > 0) return;
        pmConversationOlderRequestId = request("conversation", {
            session: "project-manager", before: pmTranscript[0].seq
        });
    }
    function resetPMConversation() {
        pmConversationRefresh.stop();
        conversationSubmissions = conversationSubmissions.filter(function(item) { return item.sessionId !== "project-manager" || !item.accepted; });
        pmTranscript = [];
        pmConversationRequestId = "";
        pmConversationOlderRequestId = "";
        pmConversationHasOlder = false;
        pmView.resetHistory();
        loadPMConversation();
    }
    function updatePMTranscript(incoming) {
        // Avoid rebuilding saved delegates when a refresh has no new records.
        var changed = incoming.length !== pmTranscript.length;
        if (!changed) for (var i = 0; i < incoming.length; ++i) {
            if (incoming[i].id !== pmTranscript[i].id
                    || !!incoming[i].partial !== !!pmTranscript[i].partial) {
                changed = true;
                break;
            }
        }
        if (changed) pmTranscript = incoming;
    }
    function saveBasicSettings() {
        var updated = {};
        updated.shell_command_timeout_seconds = shellTimeoutField.text.trim().length > 0 ? Number(shellTimeoutField.text) : null;
        updated.max_corrections = correctionLimitField.text.trim().length ? Number(correctionLimitField.text) : null;
        updated.git_operation_timeout_seconds = gitTimeoutField.text.trim() ? Number(gitTimeoutField.text) : null;
        updated.shell_log_max_bytes = logRetentionField.text.trim() ? Math.round(Number(logRetentionField.text) * 1048576) : null;
        updated.command_preview_bytes = Math.round(Number(commandPreviewField.text) * 1024);
        updated.file_read_page_bytes = Math.round(Number(filePageField.text) * 1024);
        updated.tool_result_inline_bytes = Math.round(Number(toolInlineField.text) * 1024);
        updated.tool_result_preview_chars = Number(toolPreviewField.text);
        updated.search_file_budget = searchFilesField.text.trim() ? Number(searchFilesField.text) : null;
        updated.search_time_budget_seconds = searchTimeField.text.trim() ? Number(searchTimeField.text) : null;
        updated.conversation_page_size = Number(conversationPageField.text);
        updated.python_environment = ["auto", "venv", "disabled"][pythonEnvironmentField.currentIndex];
        updated.python_interpreter = pythonInterpreterField.text.trim() || "python3";
        updated.setup_commands = setupCommandsField.text.split("\n").filter(function(t) { return t.trim().length > 0; });
        updated.autonomy = autonomySwitch.checked ? "full" : "restricted";
        updated.enforce_dependencies = enforceDependenciesSwitch.checked;
        updated.merge_on_completion = mergeSwitch.checked; updated.theme = lightSwitch.checked ? "light" : "dark";
        updated.open_reasoning_by_default = reasoningOpenSwitch.checked;
        updated.open_tools_by_default = toolsOpenCheckBox.checked;
        updated.verification_commands = verifyField.text.split("\n").filter(function(t) { return t.trim().length > 0; });
        var available = validTeams();
        if (defaultTeam.currentIndex >= 0 && defaultTeam.currentIndex < available.length) {
            updated.default_team = available[defaultTeam.currentIndex].ref;
            updated.default_process = available[defaultTeam.currentIndex].team.processes[defaultProcess.currentIndex].id;
        }
        saveSettingsDraft(Object.assign(copyValue(settingsEditorValues), updated),
                          settingsScope.currentIndex === 0 ? "project" : "global",
                          settingsEditorSnapshots, Object.keys(updated));
    }
    function saveToolSettings() {
        try {
            var updated = {};
            updated.command_rules = JSON.parse(JSON.stringify(commandRules.rules));
            updated.tool_rules = JSON.parse(toolRulesText.text || "{}");
            updated.mcp_servers = JSON.parse(mcpServersText.text || "[]");
            if (Array.isArray(updated.tool_rules) || updated.tool_rules === null ||
                    !Array.isArray(updated.mcp_servers))
                throw new Error("Tool rules must be an object and MCP servers must be an array.");
            saveSettingsDraft(Object.assign(copyValue(settingsEditorValues), updated),
                              toolsScope.currentIndex === 0 ? "project" : "global",
                              settingsEditorSnapshots, Object.keys(updated));
        } catch (error) {
            root.statusMessage = "Invalid tool configuration: " + error;
        }
    }
    function pmProfileLabels() {
        return ["Default Project Manager"].concat(pmProfiles.map(function(p) { return p.name + (p.builtin ? " (built-in)" : ""); }));
    }
    function pmProfileChoiceId(index) {
        return index > 0 && pmProfiles[index - 1] ? pmProfiles[index - 1].id : null;
    }
    function pmProfileIndex(id) {
        if (!id) return 0;
        var index = pmProfiles.findIndex(function(p) { return p.id === id; });
        return index < 0 ? 0 : index + 1;
    }
    function currentPMProfile() {
        return pmProfiles.find(function(p) { return p.id === pmEditingProfileId; }) || null;
    }
    function loadPMProfileEditor() {
        var p = currentPMProfile();
        pmExpectedProfile = copyValue(p);
        pmProfileEditorLoaded = true;
        pmCreatingProfile = false;
        pmProfileName.text = p ? p.name : "";
        pmProfilePrompt.text = p ? (p.instructions || "") : "";
        pmProfileSkillIds = p ? (p.skills || []).slice() : [];
    }
    function selectPMProfile(index) {
        pmEditingProfileId = pmProfileChoiceId(index) || "";
        loadPMProfileEditor();
    }
    function startNewPMProfile(copyExisting) {
        var current = copyExisting ? currentPMProfile() : null;
        pmCreatingProfile = true;
        pmExpectedProfile = null;
        pmProfileEditorLoaded = true;
        pmEditingProfileId = "";
        pmProfileName.text = current ? current.name + " Copy" : "";
        pmProfilePrompt.text = current ? (current.instructions || "") : "";
        pmProfileSkillIds = current ? (current.skills || []).slice() : [];
    }
    function togglePMSkill(kind, name, checked) {
        var selected = (kind === "profile" ? pmProfileSkillIds : pmProjectSkillIds).slice();
        var index = selected.indexOf(name);
        if (checked && index < 0) selected.push(name);
        if (!checked && index >= 0) selected.splice(index, 1);
        if (kind === "profile") pmProfileSkillIds = selected;
        else pmProjectSkillIds = selected;
    }
    function togglePMCheckpoint(checkpointId, checked) {
        var selected = pmSelectedCheckpoints.slice();
        var i = selected.indexOf(checkpointId);
        if (checked && i < 0) selected.push(checkpointId);
        if (!checked && i >= 0) selected.splice(i, 1);
        pmSelectedCheckpoints = checkpointOptions
            .filter(function(option) { return selected.indexOf(option.id) >= 0; })
            .map(function(option) { return option.id; });
    }
    function pmSkillOptions(globalOnly) {
        return skills.filter(function(record) {
            return !record.error && !record.overridden && (!globalOnly || record.scope === "global");
        });
    }
    function applyPMSnapshot(data) {
        if (!data) return;
        var previousReview = pmState.active_checkpoint ? pmState.active_checkpoint.started : "";
        pmState = data.state || pmState;
        var activeReview = pmState.active_checkpoint;
        if (activeReview && activeReview.started !== previousReview) {
            checkpointSlides = [];
            checkpointPdfUrl = "";
            checkpointSlideIndex = 0;
            pmPanelExpanded = true;
            pmPanelLarge = true;
            currentPage = 0;
            request("pm_checkpoint_presentation");
        } else if (!activeReview && previousReview) {
            checkpointSlides = [];
            checkpointPdfUrl = "";
            checkpointSlideIndex = 0;
        }
        var settingsData = data.settings || pmSettings;
        var profilesData = data.profiles || [];
        var refreshEditor = pmLoadedSettingsJson !== JSON.stringify(settingsData)
            || pmLoadedProfilesJson !== JSON.stringify(profilesData)
            || pmPendingProfileId !== "";
        pmSettings = settingsData;
        pmProfiles = profilesData;
        if (data.skills) root.skills = data.skills;
        // PM state refreshes do not retrieve or replace conversation history.
        // Transcript pages are loaded through the same endpoint used by tickets.
        if (refreshEditor) {
            pmLoadedSettingsJson = JSON.stringify(settingsData);
            pmLoadedProfilesJson = JSON.stringify(profilesData);
            Qt.callLater(root.loadPMSettings);
        }
    }
    function loadPMSettings() {
        pmMode.currentIndex = pmSettings.mode === "fully_automated" ? 0 : 1;
        if (!pmProfileEditorLoaded || currentPage !== 2 || pmPendingProfileId) {
            var selectedId = pmPendingProfileId === "__default__" ? null : (pmPendingProfileId || pmSettings.profile_id);
            pmPendingProfileId = "";
            pmProfile.currentIndex = pmProfileIndex(selectedId);
            selectPMProfile(pmProfile.currentIndex);
        }
        pmProjectInstructions.text = pmSettings.project_instructions || "";
        pmProjectSkillIds = (pmSettings.project_skills || []).slice();
        pmProvider.currentIndex = providerChoiceIndex(pmSettings.provider_id);
        pmMaxConcurrent.value = Number(pmSettings.max_concurrent_tickets || 4);
        pmWaitCurrent.checked = !!pmSettings.wait_for_current_tickets;
        pmAnswerQuestions.checked = !!pmSettings.answer_ticket_questions;
        pmUncertainty.currentIndex = pmSettings.uncertainty === "ask" ? 1 : 0;
        pmArchive.checked = !!pmSettings.allow_archive;
        pmDelete.checked = !!pmSettings.allow_delete;
        pmFormalCheckpoints.checked = !!pmSettings.formal_checkpoints_enabled;
        pmSelectedCheckpoints = (pmSettings.formal_checkpoints || checkpointOptions.map(function(x) { return x.id; })).slice();
    }
    function pmSettingsDraft() {
        return {
            mode: pmMode.currentIndex === 0 ? "fully_automated" : "restricted",
            provider_id: providerChoiceId(pmProvider.currentIndex),
            profile_id: pmProfileChoiceId(pmProfile.currentIndex),
            project_instructions: pmProjectInstructions.text,
            project_skills: pmProjectSkillIds,
            max_concurrent_tickets: pmMaxConcurrent.value,
            wait_for_current_tickets: pmWaitCurrent.checked,
            answer_ticket_questions: pmAnswerQuestions.checked,
            uncertainty: pmUncertainty.currentIndex === 1 ? "ask" : "continue",
            allow_archive: pmArchive.checked,
            allow_delete: pmDelete.checked,
            formal_checkpoints_enabled: pmFormalCheckpoints.checked,
            formal_checkpoints: pmSelectedCheckpoints
        };
    }
    function savePMSettings() {
        request("pm_settings", {settings: pmSettingsDraft()});
    }
    function savePMDefaults() {
        request("pm_save_defaults", {settings: pmSettingsDraft()});
    }
    function usePMDefaults() {
        request("pm_use_defaults");
    }
    function loadSettings() {
        settingsEditorValues = copyValue(settings);
        settingsEditorSnapshots = copyValue(settingsSnapshots);
        settingsEditorLoaded = true;
        settingsReloadRequested = false;
        settingsReloadRequestId = "";
        shellTimeoutField.text = settings.shell_command_timeout_seconds === null || settings.shell_command_timeout_seconds === undefined ? "" : String(settings.shell_command_timeout_seconds);
        correctionLimitField.text = settings.max_corrections === null || settings.max_corrections === undefined ? "" : String(settings.max_corrections);
        autonomySwitch.checked = settings.autonomy === "full"; mergeSwitch.checked = settings.merge_on_completion;
        enforceDependenciesSwitch.checked = settings.enforce_dependencies !== false;
        commandRules.rules = JSON.parse(JSON.stringify(settings.command_rules || []));
        toolRulesText.text = JSON.stringify(settings.tool_rules || {}, null, 2);
        mcpServersText.text = JSON.stringify(settings.mcp_servers || [], null, 2);
        gitTimeoutField.text = settings.git_operation_timeout_seconds == null ? "" : String(settings.git_operation_timeout_seconds);
        logRetentionField.text = settings.shell_log_max_bytes == null ? "" : String(settings.shell_log_max_bytes / 1048576);
        commandPreviewField.text = String((settings.command_preview_bytes || 65536) / 1024);
        filePageField.text = String((settings.file_read_page_bytes || 262144) / 1024);
        toolInlineField.text = String((settings.tool_result_inline_bytes || 300000) / 1024);
        toolPreviewField.text = String(settings.tool_result_preview_chars === undefined ? 40000 : settings.tool_result_preview_chars);
        searchFilesField.text = settings.search_file_budget == null ? "" : String(settings.search_file_budget);
        searchTimeField.text = settings.search_time_budget_seconds == null ? "" : String(settings.search_time_budget_seconds);
        conversationPageField.text = String(settings.conversation_page_size || 200);
        pythonEnvironmentField.currentIndex = Math.max(0, ["auto", "venv", "disabled"].indexOf(settings.python_environment || "auto"));
        pythonInterpreterField.text = settings.python_interpreter || "python3";
        setupCommandsField.text = (settings.setup_commands || []).join("\n");
        lightSwitch.checked = settings.theme === "light"; reasoningOpenSwitch.checked = !!settings.open_reasoning_by_default; toolsOpenCheckBox.checked = !!settings.open_tools_by_default; verifyField.text = settings.verification_commands.join("\n");
        defaultTeam.currentIndex = Math.max(0, validTeams().findIndex(function(t) { return t.ref === settings.default_team; }));
        Qt.callLater(function() { var t = root.validTeams()[defaultTeam.currentIndex]; if (t) defaultProcess.currentIndex = Math.max(0, t.team.processes.findIndex(function(p) { return p.id === root.settings.default_process; })); });
    }
    onClosing: function(close) { if (!closingConfirmed) { close.accepted = false; quitDialog.open(); } }
    Timer { id: conversationRefresh; interval: 80; onTriggered: root.loadConversation() }
    Timer { id: pmConversationRefresh; interval: 80; onTriggered: root.loadPMConversation() }
    Timer { id: refreshTimer; interval: 300; onTriggered: root.refresh() }
    Timer {
        interval: 1000; running: root.engineReady; repeat: true
        onTriggered: {
            if (!root.generationRateRequestId)
                root.generationRateRequestId = root.request("generation_rate");
            else
                root.generationRate = ({tokens_per_second: null, active: 0});
        }
    }
    Timer { interval: 3000; running: root.engineReady; repeat: true; onTriggered: { if (root.selectedTicket && inspector.opened) root.request("detail", {ticket: root.selectedTicket}); } }

    Connections {
        target: backend
        function onReady(json) {
            var data = JSON.parse(json); root.engineReady = true; root.projectPath = data.project;
            root.statusMessage = data.notice || "Project ready. Work stays in ticket worktrees.";
            root.request("snapshot");
        }
        function onFatal(message) { root.statusMessage = message; errorText.text = message; errorDialog.open(); }
        function onEvent(json) {
            var event = JSON.parse(json);
            if (event.kind === "EpicChanged") {
                root.request("epic_list");
                if (event.data.deleted && root.epicDetail.epic && root.epicDetail.epic.id === event.data.epic_id) {
                    epicDialog.close();
                    root.epicDetail = ({});
                }
            }
            if (event.data && event.data.input) root.acceptConversationInput(event.data.input, event.session_id);
            var targetView = root.conversationForSession(event.session_id);
            if (event.kind === "ConversationTurnInvalidated") {
                root.rememberInvalidatedTurn(event.session_id, event.data.turn_id);
                if (targetView) targetView.invalidateTurn(event.data.turn_id);
                return;
            }
            // Preserve invalidation even when a conversation is not selected.
            // Switching away and back must not revive queued stale packets.
            if (event.data && event.data.turn_id && root.invalidatedConversationTurns[event.session_id + ":" + event.data.turn_id] &&
                    ["ModelTextDelta", "ModelReasoningDelta", "ModelToolDelta", "DiscussionDelta", "ProjectManagerDelta",
                     "ModelGenerationStarted", "DiscussionGenerationStarted", "ProjectManagerGenerationStarted"].indexOf(event.kind) >= 0) return;
            if (event.kind === "ConversationTurnFinished" && targetView &&
                    (!targetView.processingTurnId || targetView.processingTurnId === event.data.turn_id)) targetView.clearProcessing();
            if (["ModelGenerationStarted", "DiscussionGenerationStarted", "ProjectManagerGenerationStarted"].indexOf(event.kind) >= 0 && targetView)
                targetView.generationStarted(event.data);
            if (["ModelGenerationFinished", "DiscussionGenerationFinished", "ProjectManagerGenerationFinished"].indexOf(event.kind) >= 0 && targetView)
                targetView.generationFinished(event.data);
            if (event.kind === "ConversationTurnStarted" || event.kind === "ConversationTurnFinished") {
                root.setConversationTurn(event.session_id, event.data.turn_id, event.kind === "ConversationTurnStarted", event.data.activity_revision);
            } else if (event.kind === "StepAttemptStarted") {
                refreshTimer.restart();
                if (event.ticket_id === root.selectedTicket && inspector.opened) {
                    root.selectSession(event.session_id);
                    root.request("detail", {ticket: root.selectedTicket});
                }
            } else if (["ModelTextDelta", "ModelReasoningDelta", "ModelToolDelta"].indexOf(event.kind) >= 0) {
                conversationView.appendDelta(event);
            } else if (event.kind === "DiscussionDelta") {
                if (event.session_id === discussionView.sessionId) {
                    var mapped = event.data.kind === "text" ? "ModelTextDelta" : (event.data.kind === "reasoning" ? "ModelReasoningDelta" : (event.data.kind === "tool_delta" ? "ModelToolDelta" : ""));
                    if (mapped) discussionView.appendDelta({kind: mapped, session_id: event.session_id, data: {request_id: event.data.request_id, turn_id: event.data.turn_id, purpose: event.data.purpose, value: event.data.value}});
                }
            } else if (event.kind === "DiscussionChanged") {
                root.refreshDiscussions();
                if (root.selectedDiscussion.id && event.session_id === discussionView.sessionId)
                    root.discussionHistoryRequestId = root.request("discussion_history", {discussion: root.selectedDiscussion.id});
            } else if (event.kind === "ProjectManagerGenerationFinished") {
                pmConversationRefresh.restart();
            } else if (event.kind === "ProjectManagerDelta") {
                var pmMapped = event.data.kind === "text" ? "ModelTextDelta" : (event.data.kind === "reasoning" ? "ModelReasoningDelta" : (event.data.kind === "tool_delta" ? "ModelToolDelta" : ""));
                if (pmMapped) pmView.appendDelta({kind: pmMapped, session_id: event.session_id, data: {request_id: event.data.request_id, turn_id: event.data.turn_id, purpose: event.data.purpose, value: event.data.value}});
            } else if (event.kind === "ProjectManagerChanged") {
                // ProjectManager.open() emits this during initialization. The initial
                // snapshot will load its state once the engine is ready.
                if (!root.engineReady) return;
                root.request("pm_snapshot");
                if (event.data && event.data.history_reset) root.resetPMConversation();
                else pmConversationRefresh.restart();
                refreshTimer.restart();
            } else {
                refreshTimer.restart();
                if (event.session_id === root.selectedSession && ["ConversationChanged", "FeedbackQueued", "StepAttemptCompleted"].indexOf(event.kind) >= 0)
                    conversationRefresh.restart();
                if (event.kind === "QuestionRequested" || event.kind === "ApprovalRequested") { root.statusMessage = "A ticket needs your input."; }
                if (event.kind === "IntegrationBlocked" || event.kind === "ExecutionInterrupted") root.statusMessage = event.data.error || event.data.message || "Execution interrupted.";
            }
        }
        function onResponse(identity, action, json) {
            var envelope = JSON.parse(json);
            if (action === "generation_rate") {
                if (identity === root.generationRateRequestId) {
                    root.generationRateRequestId = "";
                    root.generationRate = envelope.ok ? envelope.data : ({tokens_per_second: null, active: 0});
                }
                return;
            }
            root.settleConversationSubmission(identity, envelope);
            if (action === "step_diff") {
                var pending = root.stepDiffRequests[identity];
                if (!pending) return;
                var remaining = Object.assign({}, root.stepDiffRequests);
                delete remaining[identity];
                root.stepDiffRequests = remaining;
                if (pending.ticket !== root.selectedTicket) return;
                var cache = Object.assign({}, root.stepDiffCache);
                if (envelope.ok && envelope.data.ticket === pending.ticket && envelope.data.attempt === pending.attempt)
                    cache[pending.attempt] = {loading: false, changed: envelope.data.changed, text: envelope.data.text, error: ""};
                else
                    cache[pending.attempt] = {loading: false, changed: false, text: "", error: envelope.ok ? "Response did not match the selected attempt." : envelope.error};
                root.stepDiffCache = cache;
                return;
            }
            if (!envelope.ok) {
                if (action === "ticket_note") root.ticketNoteBusy = false;
                if (action === "pm_checkpoint_decision") root.checkpointDecisionBusy = false;
                if (action === "epic_create") root.epicCreateBusy = false;
                if (action === "epic_delete") root.epicDeleteBusy = false;
                root.statusMessage = envelope.error; errorText.text = envelope.error; errorDialog.open();
                if (action === "discussion_ticket_draft") { root.ticketDraftBusy = false; root.ticketDraftRequestId = ""; }
                if (action === "pause_all" || action === "resume_all") root.globalExecutionBusy = false;
                if (action === "conversation") {
                    if (identity === root.conversationOlderRequestId) root.conversationOlderRequestId = "";
                    if (identity === root.pmConversationOlderRequestId) root.pmConversationOlderRequestId = "";
                    if (identity === root.pmConversationRequestId) root.pmConversationRequestId = "";
                }
                return;
            }
            var data = envelope.data;
            if (action === "snapshot") { root.applyConversationActivity(data); root.tickets = data.board; if (root.availableTools.length === 0) root.availableTools = data.native_tools || []; root.teams = data.teams; root.settings = data.settings; root.settingsSnapshots = data.settings_snapshots || ({}); root.providerPool = data.providers || root.providerPool; root.skills = data.skills; root.discussions = data.discussions || []; root.dark = data.settings.theme !== "light"; if (!root.settingsEditorLoaded || root.settingsReloadRequested || root.settingsReloadRequestId === identity || (root.currentPage !== 5 && root.currentPage !== 6 && !advancedDialog.visible)) root.loadSettings(); root.applyPMSnapshot(data.project_manager); if (!root.pmConversationRequestId && root.pmTranscript.length === 0) root.loadPMConversation(); }
            else if (action === "tool_catalog") {
                root.availableTools = data.tools;
                root.statusMessage = data.errors.length ? data.errors.map(function(error) { return error.server + ": " + error.error; }).join("; ") : "Tool discovery complete.";
            }
            else if (action === "board") root.tickets = data;
            else if (action === "detail") {
                if (data.ticket.id === root.selectedTicket) {
                    var oldState = root.detail.run ? root.detail.run.state : "";
                    root.detail = data;
                    if (root.selectedSession && !(data.attempts || []).some(function(attempt) { return attempt.session_id === root.selectedSession; })) {
                        root.selectedSession = "";
                        root.transcript = [];
                        root.conversationRequestId = "";
                        root.conversationOlderRequestId = "";
                        root.conversationHasOlder = false;
                        conversationView.resetLive();
                        root.stepConversationOpen = false;
                    } else if (data.run && data.run.state !== oldState && root.selectedSession) {
                        conversationRefresh.restart();
                    }
                }
            }
            else if (action === "epic_list") root.epics = data;
            else if (action === "epic_create") {
                root.epicCreateBusy = false;
                newEpicDialog.close();
                root.request("epic_list");
                root.openEpic(data.epic.id);
                root.statusMessage = "Epic created.";
            }
            else if (action === "epic_delete") {
                root.epicDeleteBusy = false;
                epicDeleteDialog.close();
                epicDialog.close();
                root.epicDetail = ({});
                root.pendingDeleteEpic = ({});
                root.request("epic_list");
                root.refresh();
                root.statusMessage = "Epic deleted. " + data.detached_ticket_count + " ticket(s) retained with their original keys.";
            }
            else if (action === "epic_detail") {
                if (root.epicDetailRequestId && identity !== root.epicDetailRequestId) return;
                root.epicDetail = data;
                root.epicEditing = false;
                root.loadEpicEditor();
                epicDialog.open();
            }
            else if (action === "epic_edit") {
                root.epicEditing = false;
                root.openEpic(data.epic.id);
                root.request("epic_list");
                root.statusMessage = "Epic updated.";
            }
            else if (action === "delete_attempt") {
                root.expandedStepOutputs = ({});
                root.expandedStepDiffs = ({});
                root.stepDiffCache = ({});
                root.stepDiffRequests = ({});
                root.pendingDeleteAttempt = ({});
                root.selectedSession = "";
                root.transcript = [];
                root.conversationRequestId = "";
                root.conversationOlderRequestId = "";
                root.conversationHasOlder = false;
                conversationView.resetLive();
                root.stepConversationOpen = false;
                inspectTabs.currentIndex = 1;
                root.statusMessage = "Deleted " + data.deleted + " attempt(s). Ticket rewound and paused." +
                    ((data.cleanup_warnings || []).length ? " Some old checkpoint or artifact files could not be cleaned up." : "");
                root.request("detail", {ticket: data.ticket});
                root.refresh();
            }
            else if (action === "delete_ticket") {
                inspector.close();
                root.selectedTicket = "";
                root.stepConversationOpen = false;
                root.stepsScrollPosition = 0;
                root.detail = ({});
                root.expandedStepOutputs = ({});
                root.expandedStepDiffs = ({});
                root.stepDiffCache = ({});
                root.stepDiffRequests = ({});
                root.selectedSession = "";
                root.transcript = [];
                root.conversationRequestId = "";
                root.conversationOlderRequestId = "";
                root.conversationHasOlder = false;
                root.fileList = [];
                root.selectedJob = "";
                conversationView.resetLive();
                root.statusMessage = data.key + " permanently deleted.";
                root.refresh();
            }
            else if (action === "create") { newTicketDialog.close(); root.pendingSourceDiscussion = ""; root.pendingSourceDiscussionTitle = ""; root.pendingDraftTitle = ""; root.pendingDraftDescription = ""; root.openTicket(data.id); root.refresh(); }
            else if (action === "conversation") {
                if (data.session === "project-manager") {
                    var pmPage = (data.messages || []).filter(function(record) {
                        return record.body && record.body.role !== "system";
                    });
                    if (identity === root.pmConversationOlderRequestId) {
                        root.updatePMTranscript(root.mergeConversationRows(pmPage, root.pmTranscript));
                        root.pmConversationHasOlder = data.has_older;
                        root.pmConversationOlderRequestId = "";
                    } else if (identity === root.pmConversationRequestId) {
                        var pmWasEmpty = root.pmTranscript.length === 0;
                        root.updatePMTranscript(root.mergeConversationRows(root.pmTranscript, pmPage));
                        if (pmWasEmpty) root.pmConversationHasOlder = data.has_older;
                    }
                } else if (data.session === root.selectedSession && identity === root.conversationOlderRequestId) {
                    root.transcript = root.mergeConversationRows(data.messages, root.transcript);
                    root.conversationHasOlder = data.has_older;
                    root.conversationOlderRequestId = "";
                } else if (data.session === root.selectedSession && identity === root.conversationRequestId) {
                    var wasEmpty = root.transcript.length === 0;
                    root.transcript = root.mergeConversationRows(root.transcript, data.messages);
                    if (wasEmpty) root.conversationHasOlder = data.has_older;
                }
            }
            else if (action === "file_list") { if (data.ticket === root.selectedTicket) root.fileList = data.files; }
            else if (action === "pm_checkpoint_presentation") {
                var currentReview = root.pmState.active_checkpoint;
                if (currentReview && currentReview.started === data.started) {
                    root.checkpointSlides = data.slides || [];
                    root.checkpointPdfUrl = data.pdf_url || "";
                    root.checkpointSlideIndex = 0;
                }
            }
            else if (action === "pm_checkpoint_decision") {
                root.checkpointDecisionBusy = false;
                root.applyPMSnapshot(data);
                pmConversationRefresh.restart();
                root.statusMessage = "Engineering checkpoint decision recorded.";
            }
            else if (action === "models" || action === "provider_models") { root.models = data; modelsDialog.open(); }
            else if (["providers", "save_provider", "default_provider", "delete_provider"].indexOf(action) >= 0) {
                root.providerPool = data;
                root.loadPMSettings();
                root.statusMessage = "Provider Pool updated.";
                if (action === "save_provider") providerDialog.close();
            }
            else if (action === "settings" || action === "reset_settings" || action === "save_team") { if (action !== "save_team") root.settingsReloadRequested = true; else teamManager.savedRef = data.ref; root.request("snapshot"); root.statusMessage = "Configuration saved."; advancedDialog.close(); }
            else if (action === "preview_checkpoint") { root.pendingRestore = data; restoreText.text = JSON.stringify(data, null, 2); restoreDialog.open(); }
            else if (action === "job") { root.selectedJob = data.id; jobOutput.text = data.command + "\nState: " + data.status + "; exit: " + data.exit_code + "\n\n" + data.output + (data.partial ? "\n[More output remains; use the CLI job --offset command.]" : ""); }
            else if (action === "discussion_list") {
                root.discussions = data;
                if (root.selectedDiscussion && root.selectedDiscussion.id) {
                    var current = data.find(function(item) { return item.id === root.selectedDiscussion.id; });
                    if (current) root.selectedDiscussion = current;
                    else root.selectDiscussion(null);
                }
                if ((!root.selectedDiscussion || !root.selectedDiscussion.id) && data.length > 0) root.selectDiscussion(data[0]);
            }
            else if (action === "discussion_create") { root.selectDiscussion(data); root.refreshDiscussions(); }
            else if (action === "discussion_ticket_draft") {
                if (identity === root.ticketDraftRequestId) {
                    root.ticketDraftBusy = false;
                    root.ticketDraftRequestId = "";
                    root.prepareNewTicket(data.discussion.id, data.discussion.title, data.title, data.description);
                }
            }
            else if (action === "discussion_rename") { if (root.selectedDiscussion.id === data.id) root.selectedDiscussion = data; root.refreshDiscussions(); discussionRenameDialog.close(); }
            else if (action === "discussion_archive") {
                if (root.selectedDiscussion.id === data.id) {
                    if (data.archived && !showArchivedDiscussions.checked) root.selectDiscussion(null);
                    else root.selectedDiscussion = data;
                }
                root.refreshDiscussions();
            }
            else if (action === "discuss") {
                if (data.discussion && root.selectedDiscussion.id === data.discussion.id) {
                    root.selectedDiscussion = data.discussion;
                    root.discussionHistoryRequestId = root.request("discussion_history", {discussion: data.discussion.id});
                }
                root.refreshDiscussions();
            }
            else if (action === "discussion_history") {
                if (identity === root.discussionHistoryRequestId && root.selectedDiscussion.id === data.discussion.id) {
                    root.selectedDiscussion = data.discussion;
                    root.discussionTranscript = data.messages;
                    // Keep any next-turn deltas received while history was loading.
                    // ConversationView promotes a live row when its saved turn arrives.
                }
            }
            else if (action === "pause_all" || action === "resume_all") {
                root.globalExecutionBusy = false;
                root.request("pm_snapshot");
                root.refresh();
                if (root.selectedTicket && inspector.opened) root.request("detail", {ticket: root.selectedTicket});
                var verb = action === "pause_all" ? "Paused " : "Resumed ";
                var pmText = data.project_manager_status === "off" ? "Project Manager remains Off."
                    : (data.project_manager_status === "paused" ? "Project Manager paused." : "Project Manager running.");
                root.statusMessage = verb + data.tickets + " ticket(s). " + pmText;
                if (data.errors && data.errors.length) {
                    errorText.text = "Some executions could not be updated:\n" + data.errors.join("\n");
                    errorDialog.open();
                }
            }
            else if (action === "pm_delete_message" || action === "pm_clear_conversation") {
                root.statusMessage = action === "pm_clear_conversation"
                    ? "Project Manager conversation cleared."
                    : "Project Manager message deleted.";
            }
            else if (["pm_snapshot", "pm_resume", "pm_pause", "pm_off", "pm_message"].indexOf(action) >= 0) {
                root.applyPMSnapshot(data);
                if (action === "pm_message") pmConversationRefresh.restart();
                root.refresh();
            }
            else if (action === "pm_profile_save") {
                root.pmPendingProfileId = data.id;
                root.request("pm_snapshot");
                root.statusMessage = "Global Project Manager profile saved.";
            }
            else if (action === "pm_profile_delete") {
                root.pmPendingProfileId = "__default__";
                root.request("pm_snapshot");
                root.statusMessage = "Project Manager profile deleted.";
            }
            else if (action === "pm_profiles") {
                root.pmProfiles = data;
                root.loadPMSettings();
            }
            else if (action === "pm_settings" || action === "pm_use_defaults") {
                root.pmSettings = data;
                if (action === "pm_use_defaults") root.pmProfileEditorLoaded = false;
                root.loadPMSettings();
                root.request("pm_snapshot");
                root.statusMessage = action === "pm_use_defaults" ? "Global Project Manager defaults applied." : "Project Manager settings saved.";
            }
            else if (action === "pm_save_defaults") {
                root.statusMessage = "Global Project Manager defaults saved. Current project settings unchanged.";
            }
            else if (action === "pm_stop") {
                root.request("pm_snapshot");
            }
            else if (action === "archive") {
                root.refresh();
                root.statusMessage = "Ticket archive status updated.";
            }
            else if (action === "ticket_note") {
                root.ticketNoteBusy = false;
                if (data.ticket_id === root.selectedTicket) {
                    ticketNoteInput.clear();
                    root.request("detail", {ticket: root.selectedTicket});
                }
                root.statusMessage = "Ticket note added.";
            }
            else if (action === "backup" || action === "export") { root.statusMessage = "Saved " + data.path; pathDialog.close(); }
            else if (["code", "diff", "compare_file", "integration_diff", "request"].indexOf(action) < 0) { refreshTimer.restart(); root.statusMessage = "Action recorded: " + action.replace(/_/g, " "); }
        }
    }

    header: Rectangle {
        height: 66; color: root.panel
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: root.borderColor }
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 24; anchors.rightMargin: 24; spacing: 16
            Rectangle { width: 30; height: 30; radius: 8; color: "#8ad8bd"; Text { anchors.centerIn: parent; text: "A"; color: "#193b31"; font.pixelSize: 20; font.bold: true } }
            Text { text: "AGILECODE"; color: root.ink; font.pixelSize: 16; font.weight: Font.DemiBold; font.letterSpacing: 2 }
            Rectangle { width: 1; height: 24; color: root.borderColor }
            Text { text: root.projectPath; color: root.muted; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true }
            ActionButton {
                objectName: "pauseAll"
                text: "Pause All"
                danger: true; dark: root.dark
                enabled: root.engineReady && !root.globalExecutionBusy
                onClicked: {
                    root.globalExecutionBusy = true;
                    root.statusMessage = "Pausing tickets and Project Manager…";
                    root.request("pause_all");
                }
            }
            ActionButton {
                objectName: "resumeAll"
                text: "Resume All"
                primary: true; dark: root.dark
                enabled: root.engineReady && !root.globalExecutionBusy
                onClicked: {
                    root.globalExecutionBusy = true;
                    root.statusMessage = "Resuming tickets and Project Manager…";
                    root.request("resume_all");
                }
            }
            Rectangle { width: 7; height: 7; radius: 4; color: root.engineReady ? (root.dark ? "#8ad8bd" : "#247655") : (root.dark ? "#c8a578" : "#8b5a20") }
            Text { text: root.engineReady ? "ENGINE READY" : "STARTING"; font.pixelSize: 10; color: root.muted; font.letterSpacing: 1 }
            Text { text: "0.1.0"; font.pixelSize: 11; color: root.muted }
        }
    }
    footer: Rectangle {
        height: 38; color: root.panel
        Rectangle { width: parent.width; height: 1; color: root.borderColor }
        Text { anchors.fill: parent; anchors.leftMargin: 24; anchors.rightMargin: 24; verticalAlignment: Text.AlignVCenter; text: root.statusMessage; font.pixelSize: 12; color: root.muted; elide: Text.ElideRight }
    }
    RowLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            Layout.fillHeight: true; Layout.preferredWidth: 204; color: root.panel
            Rectangle { anchors.right: parent.right; height: parent.height; width: 1; color: root.borderColor }
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 17; spacing: 9
                Text { text: "WORKSPACE"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1.5; Layout.topMargin: 10; Layout.bottomMargin: 10 }
                Repeater {
                    model: ["Ticket board", "Project discussions", "Project Manager", "Teams & processes", "Provider Pool", "Settings", "Tools"]
                    delegate: ActionButton {
                        required property string modelData
                        required property int index
                        text: modelData; dark: root.dark; primary: root.currentPage === index
                        Layout.fillWidth: true
                        onClicked: { root.currentPage = index; if (index === 0) root.loadPMConversation(); if (index === 1) root.refreshDiscussions(); if (index === 2) root.request("pm_snapshot"); }
                    }
                }
                Item { Layout.fillHeight: true }
                Rectangle {
                    Layout.fillWidth: true; height: 113 + (generationRateLabel.visible ? generationRateLabel.implicitHeight + 7 : 0); radius: 8; color: root.dark ? "#20342f" : "#e2f2e9"
                    Column {
                        anchors.fill: parent; anchors.margins: 12; spacing: 7
                        Text { text: "DEFAULT PROVIDER"; font.pixelSize: 10; font.letterSpacing: 1; color: root.dark ? "#9bddc3" : "#24694e" }
                        Text { width: parent.width; text: root.defaultProviderEntry() ? (root.defaultProviderEntry().name + (root.defaultProviderEntry().profile.model ? " · " + root.defaultProviderEntry().profile.model : "")) : "Not configured"; wrapMode: Text.WordWrap; maximumLineCount: 2; font.pixelSize: 12; color: root.ink }
                        Text {
                            id: generationRateLabel; objectName: "generationRateLabel"
                            width: parent.width
                            wrapMode: Text.WordWrap
                            visible: root.generationRate.active > 0 || !!root.generationRate.last || typeof root.generationRate.tokens_per_second === "number"
                            text: {
                                var live = root.generationRate.tokens_per_second;
                                var last = root.generationRate.last;
                                if (typeof live === "number")
                                    return "Total: " + live.toFixed(1) + " tok/s";
                                if (last) {
                                    var lines = [];
                                    if (typeof last.tokens_per_second === "number")
                                        lines.push((last.source === "provider" ? "Last generation: " : "Last request: ")
                                                   + last.tokens_per_second.toFixed(1) + " tok/s"
                                                   + (last.source === "request" ? " (incl. prompt)" : ""));
                                    if (typeof last.completion_tokens === "number")
                                        lines.push("Last output: " + last.completion_tokens + " tokens");
                                    if (typeof last.total_tokens === "number")
                                        lines.push("Last total: " + last.total_tokens + " tokens");
                                    if (lines.length)
                                        return lines.join("\n");
                                }
                                return root.generationRate.active > 0 ? "Waiting for token usage" : "";
                            }
                            font.pixelSize: 12; color: root.dark ? "#9bddc3" : "#24694e"
                        }
                        Text { text: "Independent ticket worktrees"; font.pixelSize: 10; color: root.muted }
                    }
                }
            }
        }
        StackLayout {
            currentIndex: root.currentPage; Layout.fillWidth: true; Layout.fillHeight: true
            Item {
                id: boardPage
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 25; spacing: 14
                    RowLayout {
                        Layout.fillWidth: true
                        Column {
                            spacing: 5
                            Text { text: showArchived.checked ? "Archived tickets" : "Ticket board"; color: root.ink; font.pixelSize: 27; font.weight: Font.DemiBold }
                            Text { text: "Plan, execute, verify, and integrate — one ticket at a time or in parallel."; color: root.muted; font.pixelSize: 12 }
                        }
                        Item { Layout.fillWidth: true }
                        ActionButton { text: "Refresh"; dark: root.dark; onClicked: root.refresh() }
                        ActionButton { objectName: "manageEpics"; text: "Epics"; dark: root.dark; enabled: root.engineReady; onClicked: { root.request("epic_list"); epicsDialog.open(); } }
                        ActionButton { text: "+ New ticket"; primary: true; dark: root.dark; enabled: root.engineReady; onClicked: root.prepareNewTicket("", "") }
                    }
                    RowLayout {
                        Input { id: searchField; Layout.fillWidth: true; dark: root.dark; placeholderText: "Filter tickets by title or key…" }
                        StateCheckBox { id: showArchived; objectName: "ticketArchiveView"; label: "Archive view"; onToggled: root.refresh() }
                        Text { text: root.tickets.filter(function(ticket) { return !!ticket.archived === showArchived.checked; }).length + " tickets"; color: root.muted; font.pixelSize: 12 }
                    }
                    Flickable {
                        id: boardScroller
                        visible: !(root.pmState.active_checkpoint && root.pmPanelExpanded && root.pmPanelLarge)
                        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 160
                        contentWidth: boardLanes.width; contentHeight: height
                        flickableDirection: Flickable.HorizontalFlick
                        boundsBehavior: Flickable.StopAtBounds
                        clip: true
                        ScrollBar.horizontal: ScrollBar {}
                        RowLayout {
                            id: boardLanes
                            width: Math.max(boardScroller.width, root.cancelledColumnCollapsed ? 792 : 856)
                            height: boardScroller.height
                            spacing: 14
                        Repeater {
                            model: root.states
                            delegate: Rectangle {
                                id: lane
                                required property string modelData
                                required property int index
                                Layout.fillWidth: !(lane.modelData === "Cancelled" && root.cancelledColumnCollapsed)
                                Layout.fillHeight: true
                                Layout.minimumWidth: lane.modelData === "Cancelled" && root.cancelledColumnCollapsed ? 96 : 160
                                Layout.maximumWidth: lane.modelData === "Cancelled" && root.cancelledColumnCollapsed ? 96 : 100000
                                color: root.dark ? "#14212c" : "#eaf0f5"; radius: 10
                                border.color: drop.containsDrag ? (root.dark ? "#8ad8bd" : "#247655") : root.borderColor
                                ColumnLayout {
                                    anchors.fill: parent; anchors.margins: 12; spacing: 13
                                    RowLayout {
                                        Layout.fillWidth: true; Layout.topMargin: 3; Layout.bottomMargin: 4
                                        Rectangle { width: 7; height: 7; radius: 4; visible: lane.modelData !== "Cancelled" || !root.cancelledColumnCollapsed; color: (root.dark ? ["#90a5b9", "#d6b484", "#91bbdc", "#8ad8bd", "#adb0b6"] : ["#536e86", "#8b5a20", "#286484", "#247655", "#737b84"])[lane.index] }
                                        Text { text: lane.modelData; visible: lane.modelData !== "Cancelled" || !root.cancelledColumnCollapsed; color: root.ink; font.pixelSize: 13; font.weight: Font.DemiBold }
                                        Item { Layout.fillWidth: true }
                                        Text { text: root.filtered(lane.modelData).length; color: root.muted; font.pixelSize: 12 }
                                        ToolButton {
                                            objectName: lane.modelData === "Cancelled" ? "toggleCancelledColumn" : ""
                                            visible: lane.modelData === "Cancelled"
                                            text: root.cancelledColumnCollapsed ? "›" : "‹"
                                            implicitWidth: 22; implicitHeight: 24
                                            ToolTip.visible: hovered
                                            ToolTip.text: root.cancelledColumnCollapsed ? "Expand Cancelled" : "Collapse Cancelled"
                                            onClicked: root.cancelledColumnCollapsed = !root.cancelledColumnCollapsed
                                        }
                                    }
                                    ListView {
                                        id: ticketList
                                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                                        visible: lane.modelData !== "Cancelled" || !root.cancelledColumnCollapsed
                                        model: root.filtered(lane.modelData)
                                        boundsBehavior: Flickable.StopAtBounds
                                        ScrollBar.vertical: ScrollBar {}
                                        delegate: TicketCard {
                                            required property var modelData
                                            width: ticketList.width
                                            ticket: modelData; teamName: root.teamDisplay(modelData.team_ref)
                                            dark: root.dark; dragLayer: root.contentItem
                                            onSelected: function(ticketId) { root.openTicket(ticketId); }
                                            onEpicSelected: function(epicId) { root.openEpic(epicId); }
                                        }
                                        Text { anchors.centerIn: parent; visible: ticketList.count === 0; text: "No tickets"; color: root.muted; font.pixelSize: 12 }
                                    }
                                }
                                DropArea {
                                    id: drop; anchors.fill: parent; keys: ["agilecode-ticket"]
                                    onDropped: function(event) {
                                        var ordered = root.filtered(lane.modelData).filter(function(t) { return t.id !== event.source.ticketId; });
                                        var point = ticketList.mapFromItem(drop, event.x, event.y);
                                        var at = Math.max(0, Math.min(ordered.length, Math.floor((point.y + ticketList.contentY) / 147)));
                                        var position = ordered.length === 0 ? 0 : (at === 0 ? ordered[0].position - 1 : (at === ordered.length ? ordered[at-1].position + 1 : (ordered[at-1].position + ordered[at].position) / 2));
                                        root.request("move", {ticket: event.source.ticketId, state: lane.modelData, position: position, revision: event.source.ticketRevision}); event.acceptProposedAction();
                                    }
                                }
                            }
                        }
                        }
                    }
                    Rectangle {
                        id: boardProjectManagerPanel
                        objectName: "boardProjectManagerPanel"
                        Layout.fillWidth: true
                        Layout.fillHeight: !!root.pmState.active_checkpoint && root.pmPanelExpanded && root.pmPanelLarge
                        Layout.minimumHeight: root.pmPanelExpanded ? 265 : 46
                        Layout.preferredHeight: root.pmPanelExpanded
                            ? (root.pmPanelLarge ? Math.max(265, boardPage.height - (root.pmState.active_checkpoint ? 120 : 300))
                                                 : Math.min(root.pmPanelHeight, Math.max(265, boardPage.height - 350))) : 46
                        radius: 10
                        color: root.panel
                        border.color: root.borderColor
                        clip: true

                        ColumnLayout {
                            anchors.fill: parent
                            spacing: 0
                            Item {
                                id: projectManagerResizeHandle
                                objectName: "projectManagerResizeHandle"
                                visible: root.pmPanelExpanded
                                Layout.fillWidth: true
                                Layout.preferredHeight: root.pmPanelExpanded ? 12 : 0
                                Rectangle {
                                    anchors.centerIn: parent
                                    width: 54; height: 3; radius: 2
                                    color: root.muted
                                    opacity: 0.55
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.SizeVerCursor
                                    property real pressY: 0
                                    property real initialHeight: 0
                                    onPressed: function(mouse) {
                                        pressY = mapToItem(boardPage, mouse.x, mouse.y).y;
                                        initialHeight = boardProjectManagerPanel.height;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed) return;
                                        var y = mapToItem(boardPage, mouse.x, mouse.y).y;
                                        var limit = Math.max(265, boardPage.height - 350);
                                        root.pmPanelHeight = Math.round(Math.max(265,
                                            Math.min(limit, initialHeight + pressY - y)));
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 46
                                Layout.leftMargin: 12
                                Layout.rightMargin: 12
                                spacing: 10
                                ToolButton {
                                    objectName: "projectManagerPanelToggle"
                                    text: root.pmPanelExpanded ? "▾" : "▸"
                                    font.pixelSize: 16
                                    palette.buttonText: root.ink
                                    Accessible.name: root.pmPanelExpanded ? "Collapse Project Manager conversation" : "Expand Project Manager conversation"
                                    onClicked: root.pmPanelExpanded = !root.pmPanelExpanded
                                }
                                Rectangle {
                                    width: 7; height: 7; radius: 4
                                    color: root.pmState.status === "running" ? (root.dark ? "#8ad8bd" : "#247655") : root.muted
                                }
                                Text {
                                    text: "Project Manager"
                                    color: root.ink
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                }
                                Text {
                                    text: root.pmState.status === "running" ? "Running"
                                        : (root.pmState.status === "off" ? "Off" : "Paused")
                                    color: root.muted
                                    font.pixelSize: 12
                                }
                                Text {
                                    text: root.pmBusy ? "Responding…" : (root.pmState.current_activity || "")
                                    color: root.muted
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                ActionButton {
                                    text: root.pmPanelLarge ? "Restore size" : "Enlarge"
                                    dark: root.dark
                                    visible: root.pmPanelExpanded
                                    onClicked: root.pmPanelLarge = !root.pmPanelLarge
                                }
                                ActionButton {
                                    text: "Clear chat"
                                    dark: root.dark
                                    danger: true
                                    visible: root.pmPanelExpanded
                                    enabled: root.pmState.status !== "running" && root.pmTranscript.length > 0
                                    onClicked: pmClearConversationDialog.open()
                                    ToolTip.visible: hovered && root.pmState.status === "running"
                                    ToolTip.text: "Pause the Project Manager before clearing conversation history."
                                }
                            }
                            ColumnLayout {
                                visible: root.pmPanelExpanded
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                Layout.leftMargin: 12
                                Layout.rightMargin: 12
                                Layout.bottomMargin: 10
                                spacing: 8
                                Rectangle {
                                    id: checkpointPresentationPanel
                                    objectName: "pmCheckpointPresentation"
                                    visible: !!root.pmState.active_checkpoint
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: visible
                                        ? (root.pmPanelLarge ? Math.max(220, boardProjectManagerPanel.height * 0.58) : 210) : 0
                                    radius: 8
                                    color: root.dark ? "#172a36" : "#edf3f7"
                                    border.color: root.borderColor

                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 10
                                        spacing: 7
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Text {
                                                text: root.pmState.active_checkpoint
                                                    ? root.pmState.active_checkpoint.checkpoint + " — Formal Engineering Review" : ""
                                                color: root.ink
                                                font.pixelSize: 15
                                                font.weight: Font.DemiBold
                                            }
                                            Item { Layout.fillWidth: true }
                                            Text {
                                                text: root.checkpointSlides.length
                                                    ? "Slide " + (root.checkpointSlideIndex + 1) + " / " + root.checkpointSlides.length
                                                    : "Loading presentation…"
                                                color: root.muted
                                                font.pixelSize: 12
                                            }
                                        }
                                        Item {
                                            Layout.fillWidth: true
                                            Layout.fillHeight: true
                                            clip: true
                                            PdfPageImage {
                                                id: checkpointSlideImage
                                                objectName: "pmCheckpointSlideImage"
                                                anchors.fill: parent
                                                document: PdfDocument {
                                                    id: checkpointPdf
                                                    source: root.checkpointPdfUrl
                                                }
                                                visible: checkpointPdf.status === PdfDocument.Ready
                                                currentFrame: root.checkpointSlideIndex
                                                asynchronous: true
                                                cache: false
                                                fillMode: Image.PreserveAspectFit
                                                sourceSize.width: Math.max(1, width)
                                                sourceSize.height: Math.max(1, height)
                                            }
                                            Text {
                                                anchors.centerIn: parent
                                                visible: checkpointPdf.status !== PdfDocument.Ready
                                                color: root.muted
                                                text: checkpointPdf.status === PdfDocument.Error
                                                    ? checkpointPdf.error : "Loading rendered presentation…"
                                                width: parent.width
                                                wrapMode: Text.WordWrap
                                                horizontalAlignment: Text.AlignHCenter
                                            }
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            ActionButton {
                                                text: "Previous slide"
                                                dark: root.dark
                                                enabled: root.checkpointSlideIndex > 0
                                                onClicked: root.checkpointSlideIndex -= 1
                                            }
                                            ActionButton {
                                                text: "Next slide — brief"
                                                dark: root.dark
                                                enabled: root.checkpointSlideIndex + 1 < root.checkpointSlides.length
                                                onClicked: {
                                                    root.checkpointSlideIndex += 1;
                                                    var review = root.pmState.active_checkpoint;
                                                    var slide = root.checkpointSlides[root.checkpointSlideIndex];
                                                    root.request("pm_message", {text:
                                                        "Continue the " + review.checkpoint + " briefing. Present and explain slide "
                                                        + slide.number + ":\n\n"
                                                        + slide.text + "\n\nSpeaker notes:\n" + slide.notes});
                                                }
                                            }
                                            Item { Layout.fillWidth: true }
                                            ActionButton {
                                                objectName: "pmCheckpointNoGo"
                                                text: "No-Go"
                                                danger: true
                                                dark: root.dark
                                                enabled: !root.checkpointDecisionBusy
                                                onClicked: {
                                                    root.checkpointDecisionBusy = true;
                                                    root.request("pm_checkpoint_decision", {decision: "no_go"});
                                                }
                                            }
                                            ActionButton {
                                                objectName: "pmCheckpointGo"
                                                text: "Go"
                                                primary: true
                                                dark: root.dark
                                                enabled: !root.checkpointDecisionBusy
                                                onClicked: {
                                                    root.checkpointDecisionBusy = true;
                                                    root.request("pm_checkpoint_decision", {decision: "go"});
                                                }
                                            }
                                        }
                                    }
                                }
                                ConversationNavigation {
                                    Layout.fillWidth: true
                                    conversation: pmView
                                    dark: root.dark
                                }
                                ConversationView {
                                    id: pmView
                                    objectName: "projectManagerConversation"
                                    locallyAuthoredInputIds: root.authoredInputIds
                                    presentationScope: root.projectPath
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    Layout.minimumHeight: 92
                                    sessionId: "project-manager"
                                    messages: root.pmTranscript
                                    submittedMessages: root.submissionsFor(sessionId)
                                    onDraftRestoreRequested: function(identity) { root.restoreConversationDraft(identity); }
                                    dark: root.dark
                                    reasoningExpandedByDefault: !!root.settings.open_reasoning_by_default
                                    toolsExpandedByDefault: !!root.settings.open_tools_by_default
                                    assistantName: "Project Manager"
                                    allowMessageDeletion: root.pmState.status !== "running"
                                    onMessageDeletionRequested: function(messageId) {
                                        root.pmPendingMessageDeletionId = messageId;
                                        pmMessageDeleteDialog.open();
                                    }
                                    onOlderHistoryRequested: root.loadOlderPMConversation()
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    ScrollView {
                                        id: pmComposer
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: Math.min(94, Math.max(42, pmInput.contentHeight + 18))
                                        contentWidth: Math.max(0, width - 14)
                                        clip: true
                                        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                        TextArea {
                                            id: pmInput
                                            objectName: "projectManagerInput"
                                            property int draftRevision: 0
                                            onTextChanged: draftRevision += 1
                                            width: Math.max(0, pmComposer.width - 14)
                                            placeholderText: root.pmState.status === "running" ? "Correct or direct the Project Manager…" : "Add direction for the Project Manager…"
                                            wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                            selectByMouse: true
                                            padding: 9
                                            font.pixelSize: 14
                                            color: root.ink
                                            placeholderTextColor: root.muted
                                            background: Rectangle {
                                                color: root.dark ? "#101c27" : "white"
                                                radius: 7
                                                border.color: pmInput.activeFocus ? (root.dark ? "#8ad8bd" : "#247655") : root.borderColor
                                            }
                                            Keys.onReturnPressed: function(event) {
                                                if (!(event.modifiers & Qt.ShiftModifier) && pmSend.enabled) {
                                                    pmSend.clicked()
                                                    event.accepted = true
                                                } else event.accepted = false
                                            }
                                        }
                                    }
                                    ActionButton {
                                        id: pmPauseResume
                                        objectName: "projectManagerPauseResume"
                                        text: root.pmState.status === "running" ? "Pause"
                                            : (root.pmState.status === "off" ? "Turn On" : "Resume")
                                        primary: root.pmState.status !== "running"
                                        dark: root.dark
                                        enabled: root.engineReady && !root.globalExecutionBusy
                                        onClicked: {
                                            if (root.pmState.status === "running")
                                                root.stopConversation("pm_pause", {}, "project-manager")
                                            else
                                                root.request("pm_resume")
                                        }
                                    }
                                    ActionButton {
                                        id: pmSend
                                        objectName: "projectManagerSend"
                                        text: "Send"
                                        primary: true
                                        dark: root.dark
                                        enabled: pmInput.text.trim().length > 0
                                        onClicked: {
                                            root.submitConversation("pm_message", {}, pmInput, "project-manager", "")
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            Item {
                RowLayout {
                    anchors.fill: parent; anchors.margins: 24; spacing: 18
                    ColumnLayout {
                        Layout.preferredWidth: 285; Layout.minimumWidth: 240; Layout.fillHeight: true; spacing: 10
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "Discussions"; color: root.ink; font.pixelSize: 24; font.weight: Font.DemiBold }
                            Item { Layout.fillWidth: true }
                            ActionButton { text: "+ New chat"; primary: true; dark: root.dark; onClicked: root.request("discussion_create", {}) }
                        }
                        Text { text: "Separate read-only chats about this project."; color: root.muted; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        StateCheckBox { id: showArchivedDiscussions; label: "Show archived"; onToggled: root.refreshDiscussions() }
                        ListView {
                            id: discussionList
                            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 2
                            model: root.discussions
                            ScrollBar.vertical: ScrollBar {}
                            delegate: ItemDelegate {
                                required property var modelData
                                width: ListView.view.width; height: 58
                                highlighted: root.selectedDiscussion && root.selectedDiscussion.id === modelData.id
                                contentItem: Column {
                                    spacing: 4
                                    Text { width: parent.width; text: modelData.title; color: root.ink; elide: Text.ElideRight; font.pixelSize: 13; font.weight: Font.DemiBold }
                                    Text { text: (modelData.archived ? "Archived · " : "") + modelData.updated.slice(0, 16).replace("T", " "); color: root.muted; font.pixelSize: 10 }
                                }
                                background: Rectangle { color: parent.highlighted ? (root.dark ? "#253b49" : "#e3edf5") : (parent.hovered ? (root.dark ? "#1d303e" : "#eef3f7") : "transparent"); radius: 6 }
                                onClicked: root.selectDiscussion(modelData)
                            }
                            Text { anchors.centerIn: parent; visible: parent.count === 0; text: "No discussions yet."; color: root.muted; font.pixelSize: 12 }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            ActionButton { text: "Rename"; dark: root.dark; enabled: !!root.selectedDiscussion.id; onClicked: { discussionRenameText.text = root.selectedDiscussion.title || ""; discussionRenameDialog.open(); } }
                            ActionButton { text: root.selectedDiscussion.archived ? "Restore" : "Archive"; dark: root.dark; enabled: !!root.selectedDiscussion.id && !root.discussionBusy; onClicked: root.request("discussion_archive", {discussion: root.selectedDiscussion.id, archived: !root.selectedDiscussion.archived}) }
                        }
                    }
                    Rectangle { Layout.fillHeight: true; width: 1; color: root.borderColor }
                    ColumnLayout {
                        Layout.fillWidth: true; Layout.fillHeight: true; spacing: 12
                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 3
                                Text { text: root.selectedDiscussion.id ? root.selectedDiscussion.title : "Project discussion"; color: root.ink; font.pixelSize: 25; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
                                Text { text: root.selectedDiscussion.id ? (root.selectedDiscussion.archived ? "Archived discussion · restore it to continue chatting." : "Read-only investigation of the original project.") : "Open a chat or start a new one to discuss the project before creating a ticket."; color: root.muted; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                            }
                            ActionButton {
                                text: root.ticketDraftBusy ? "Drafting ticket…" : "Create ticket"
                                dark: root.dark
                                enabled: !!root.selectedDiscussion.id && !root.discussionBusy && !root.ticketDraftBusy
                                onClicked: {
                                    root.ticketDraftBusy = true;
                                    root.ticketDraftRequestId = root.request("discussion_ticket_draft", {discussion: root.selectedDiscussion.id});
                                }
                            }
                        }
                        Item {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            Text { anchors.centerIn: parent; visible: !root.selectedDiscussion.id; text: "Select a discussion or start a new chat."; color: root.muted; font.pixelSize: 13 }
                            ConversationView {
                                id: discussionView
                                objectName: "projectDiscussionView"
                                locallyAuthoredInputIds: root.authoredInputIds
                                presentationScope: root.projectPath
                                anchors.fill: parent
                                anchors.topMargin: 38
                                visible: !!root.selectedDiscussion.id
                                sessionId: root.selectedDiscussion.session_id || ""
                                submittedMessages: root.submissionsFor(sessionId)
                                onDraftRestoreRequested: function(identity) { root.restoreConversationDraft(identity); }
                                messages: root.discussionTranscript.filter(function(record) { return record.body && record.body.role !== "system"; })
                                dark: root.dark
                                reasoningExpandedByDefault: !!root.settings.open_reasoning_by_default
                                toolsExpandedByDefault: !!root.settings.open_tools_by_default
                                assistantName: "Assistant"
                            }
                            ConversationNavigation {
                                anchors.top: parent.top
                                anchors.left: parent.left
                                anchors.right: parent.right
                                visible: !!root.selectedDiscussion.id
                                conversation: discussionView
                                dark: root.dark
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            visible: !!root.selectedDiscussion.id
                            spacing: 8
                            ScrollView {
                                id: discussionComposer
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.min(132, Math.max(42, discussionInput.contentHeight + 18))
                                contentWidth: Math.max(0, width - 14)
                                clip: true
                                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                TextArea {
                                    id: discussionInput
                                    objectName: "discussionInput"
                                    property int draftRevision: 0
                                    onTextChanged: draftRevision += 1
                                    width: Math.max(0, discussionComposer.width - 14)
                                    enabled: !root.selectedDiscussion.archived
                                    placeholderText: root.selectedDiscussion.archived ? "Restore this discussion to continue…" : "Ask about your codebase…"
                                    wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                    selectByMouse: true
                                    padding: 9
                                    font.pixelSize: 14
                                    color: root.ink
                                    placeholderTextColor: root.muted
                                    selectionColor: "#396858"
                                    background: Rectangle {
                                        color: root.dark ? "#101c27" : "white"
                                        radius: 7
                                        border.color: discussionInput.activeFocus ? (root.dark ? "#8ad8bd" : "#247655") : root.borderColor
                                    }
                                    Keys.onReturnPressed: function(event) {
                                        if (!(event.modifiers & Qt.ShiftModifier) && discussionSend.enabled) {
                                            discussionSend.clicked();
                                            event.accepted = true;
                                        } else {
                                            event.accepted = false;
                                        }
                                    }
                                }
                            }
                            ActionButton {
                                id: discussionSend
                                objectName: "discussionSend"
                                text: "Send"
                                primary: true
                                dark: root.dark
                                enabled: !root.selectedDiscussion.archived && discussionInput.text.trim().length > 0
                                onClicked: {
                                    root.submitConversation("discuss", {discussion: root.selectedDiscussion.id},
                                        discussionInput, root.selectedDiscussion.session_id, root.selectedDiscussion.id);
                                }
                            }
                            ActionButton {
                                id: discussionStop
                                objectName: "discussionStop"
                                text: "Stop"
                                danger: true
                                dark: root.dark
                                visible: root.discussionBusy
                                enabled: !!root.selectedDiscussion.id
                                onClicked: root.stopConversation("discussion_stop", {discussion: root.selectedDiscussion.id}, root.selectedDiscussion.session_id)
                            }
                        }
                    }
                }
            }

            Item {
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 24
                    spacing: 12

                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: "Project Manager"; color: root.ink; font.pixelSize: 27; font.weight: Font.DemiBold }
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            visible: pmTabs.currentIndex === 0
                            Layout.preferredHeight: 28
                            Layout.preferredWidth: pmRuntimeStatusLabel.implicitWidth + 24
                            radius: 14
                            color: root.pmState.status === "running" ? (root.dark ? "#203b32" : "#e2f2e9") : root.panel
                            border.color: root.pmState.status === "running" ? (root.dark ? "#376853" : "#a6d2b9") : root.borderColor
                            Text {
                                id: pmRuntimeStatusLabel
                                objectName: "pmRuntimeStatus"
                                anchors.centerIn: parent
                                text: root.pmState.status === "running" ? "Running" : (root.pmState.status === "off" ? "Off" : "Paused")
                                color: root.pmState.status === "running" ? (root.dark ? "#8ad8bd" : "#247655") : root.muted
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                            }
                        }
                    }

                    TabBar {
                        id: pmTabs
                        objectName: "pmTabs"
                        Layout.fillWidth: true
                        TabButton { text: "Runtime" }
                        TabButton { text: "Settings" }
                    }

                    StackLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        currentIndex: pmTabs.currentIndex

                        Item {
                            ScrollView {
                                id: pmRuntimeScroll
                                objectName: "pmRuntimeScroll"
                                anchors.fill: parent
                                clip: true
                                contentWidth: availableWidth

                                ColumnLayout {
                                    width: pmRuntimeScroll.availableWidth
                                    spacing: 14

                                    Rectangle {
                                        id: pmRuntimeStatusPanel
                                        objectName: "pmRuntimeStatusPanel"
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        implicitHeight: pmRuntimeStatusContent.implicitHeight + 28
                                        radius: 8
                                        color: root.panel
                                        border.color: root.borderColor

                                        ColumnLayout {
                                            id: pmRuntimeStatusContent
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 14
                                            spacing: 12

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 12
                                                Text {
                                                    objectName: "pmRuntimeAutonomy"
                                                    text: "Autonomy: " + (root.pmSettings.mode === "fully_automated" ? "YOLO" : "Restricted")
                                                    color: root.ink
                                                    font.pixelSize: 15
                                                    font.weight: Font.DemiBold
                                                }
                                                Item { Layout.fillWidth: true }
                                                ActionButton {
                                                    objectName: "projectManagerStop"
                                                    text: "Stop current response"
                                                    danger: true
                                                    dark: root.dark
                                                    visible: root.pmBusy
                                                    onClicked: root.stopConversation("pm_stop", {}, "project-manager")
                                                }
                                                ActionButton {
                                                    objectName: "pmRuntimeTurnOff"
                                                    text: "Turn Off"
                                                    dark: root.dark
                                                    enabled: root.pmState.status !== "off"
                                                    onClicked: root.request("pm_off")
                                                }
                                            }

                                            Rectangle {
                                                Layout.fillWidth: true
                                                Layout.preferredHeight: 1
                                                color: root.borderColor
                                            }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 12
                                                Text {
                                                    text: "Current activity"
                                                    color: root.muted
                                                    font.pixelSize: 13
                                                    Layout.alignment: Qt.AlignTop
                                                }
                                                Text {
                                                    objectName: "pmRuntimeActivity"
                                                    text: root.pmState.current_activity || "Idle"
                                                    color: root.ink
                                                    font.pixelSize: 14
                                                    horizontalAlignment: Text.AlignRight
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                    Layout.minimumWidth: 0
                                                }
                                            }
                                        }
                                    }

                                    Rectangle {
                                        objectName: "pmCheckpointChecklist"
                                        visible: root.pmSettings.formal_checkpoints_enabled
                                        Layout.fillWidth: true
                                        implicitHeight: pmCheckpointListContent.implicitHeight + 28
                                        radius: 8
                                        color: root.panel
                                        border.color: root.borderColor
                                        ColumnLayout {
                                            id: pmCheckpointListContent
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 14
                                            spacing: 6
                                            Text {
                                                text: "Formal engineering checkpoints"
                                                color: root.ink
                                                font.pixelSize: 16
                                                font.weight: Font.DemiBold
                                            }
                                            Repeater {
                                                model: root.checkpointOptions.filter(function(c) {
                                                    return (root.pmSettings.formal_checkpoints || []).indexOf(c.id) >= 0;
                                                })
                                                delegate: Text {
                                                    required property var modelData
                                                    text: (root.pmState.completed_checkpoints || []).indexOf(modelData.id) >= 0
                                                        ? "✓ " + modelData.name + " — Go"
                                                        : (root.pmState.active_checkpoint && root.pmState.active_checkpoint.checkpoint === modelData.id
                                                            ? "▶ " + modelData.name + " — In review" : "□ " + modelData.name + " — Pending")
                                                    color: root.ink
                                                    font.pixelSize: 13
                                                }
                                            }
                                        }
                                    }
                                    GridLayout {
                                        id: pmRuntimeInformation
                                        objectName: "pmRuntimeInformation"
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        columns: width >= 880 ? 2 : 1
                                        columnSpacing: 12
                                        rowSpacing: 12

                                        Rectangle {
                                            id: pmRuntimeGoalsCard
                                            objectName: "pmRuntimeGoals"
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.preferredWidth: 1
                                            Layout.alignment: Qt.AlignTop
                                            implicitHeight: pmRuntimeGoalsContent.implicitHeight + 28
                                            radius: 8
                                            color: root.panel
                                            border.color: root.borderColor

                                            ColumnLayout {
                                                id: pmRuntimeGoalsContent
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.top: parent.top
                                                anchors.margins: 14
                                                spacing: 8

                                                Text {
                                                    text: "Current goals"
                                                    color: root.ink
                                                    font.pixelSize: 16
                                                    font.weight: Font.DemiBold
                                                }
                                                Repeater {
                                                    model: root.pmState.goals || []
                                                    delegate: Text {
                                                        required property string modelData
                                                        text: "• " + modelData
                                                        color: root.ink
                                                        font.pixelSize: 14
                                                        wrapMode: Text.WordWrap
                                                        Layout.fillWidth: true
                                                        Layout.minimumWidth: 0
                                                    }
                                                }
                                                Text {
                                                    visible: !(root.pmState.goals || []).length
                                                    text: "No current goals."
                                                    color: root.muted
                                                    font.pixelSize: 14
                                                }
                                            }
                                        }

                                        Rectangle {
                                            id: pmRuntimePlanCard
                                            objectName: "pmRuntimePlan"
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.preferredWidth: 1
                                            Layout.alignment: Qt.AlignTop
                                            implicitHeight: pmRuntimePlanContent.implicitHeight + 28
                                            radius: 8
                                            color: root.panel
                                            border.color: root.borderColor

                                            ColumnLayout {
                                                id: pmRuntimePlanContent
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.top: parent.top
                                                anchors.margins: 14
                                                spacing: 8

                                                Text {
                                                    text: "Current plan"
                                                    color: root.ink
                                                    font.pixelSize: 16
                                                    font.weight: Font.DemiBold
                                                }
                                                Repeater {
                                                    model: root.pmState.plan || []
                                                    delegate: Text {
                                                        required property string modelData
                                                        required property int index
                                                        text: (index + 1) + ". " + modelData
                                                        color: root.ink
                                                        font.pixelSize: 14
                                                        wrapMode: Text.WordWrap
                                                        Layout.fillWidth: true
                                                        Layout.minimumWidth: 0
                                                    }
                                                }
                                                Text {
                                                    visible: !(root.pmState.plan || []).length
                                                    text: "No current plan."
                                                    color: root.muted
                                                    font.pixelSize: 14
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        ScrollView {
                            clip: true
                            ColumnLayout {
                                width: parent.width - 20
                                spacing: 14
                                Text { text: "Project Manager profile"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                RowLayout {
                                    Layout.fillWidth: true
                                    ComboBox {
                                        id: pmProfile
                                        Layout.fillWidth: true
                                        model: root.pmProfileLabels()
                                        onActivated: root.selectPMProfile(currentIndex)
                                    }
                                    ActionButton { text: "New"; dark: root.dark; onClicked: root.startNewPMProfile(false) }
                                    ActionButton {
                                        text: "Duplicate"; dark: root.dark
                                        enabled: !!root.currentPMProfile() && !root.pmCreatingProfile
                                        onClicked: root.startNewPMProfile(true)
                                    }
                                    ActionButton {
                                        objectName: "pmProfileDelete"
                                        text: "Delete"; danger: true; dark: root.dark
                                        enabled: root.pmProfileEditable && !root.pmCreatingProfile
                                        onClicked: pmProfileDeleteDialog.loadProfile()
                                    }
                                }
                                Text {
                                    text: root.pmCreatingProfile ? "New reusable profile"
                                          : (root.pmExpectedProfile && root.pmExpectedProfile.builtin
                                             ? "Built-in profile. Automatically updated with AgileCode; duplicate it to customize."
                                             : (root.pmEditingProfileId ? "Edits to this global profile affect every project using it." : "Using AgileCode's built-in Project Manager role."))
                                    color: root.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                }
                                Text { text: "Profile name"; color: root.muted }
                                Input {
                                    id: pmProfileName; objectName: "pmProfileName"; dark: root.dark; Layout.fillWidth: true
                                    enabled: root.pmProfileEditable
                                    placeholderText: "e.g. Research Director"
                                }
                                Text { text: "Role instructions"; color: root.muted }
                                ScrollView {
                                    Layout.fillWidth: true; Layout.preferredHeight: 140; contentWidth: availableWidth; clip: true
                                    TextArea {
                                        id: pmProfilePrompt; objectName: "pmProfilePrompt"; width: parent.width; selectByMouse: true
                                        readOnly: !root.pmProfileEditable
                                        wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                        placeholderText: "Define this Project Manager's role and methodology."
                                        color: root.ink
                                    }
                                }
                                Text { text: "Skills for this profile (global library)"; color: root.muted }
                                Repeater {
                                    model: root.pmSkillOptions(true)
                                    delegate: StateCheckBox {
                                        required property var modelData
                                        label: modelData.id
                                        modified: checked !== !!(root.pmExpectedProfile && (root.pmExpectedProfile.skills || []).indexOf(modelData.id) >= 0)
                                        ToolTip.visible: hovered
                                        ToolTip.text: modelData.description
                                        enabled: root.pmProfileEditable
                                        checked: root.pmProfileSkillIds.indexOf(modelData.id) >= 0
                                        onClicked: root.togglePMSkill("profile", modelData.id, checked)
                                        Layout.fillWidth: true
                                    }
                                }
                                Text {
                                    visible: root.pmSkillOptions(true).length === 0
                                    text: "No global skills found. Add them under the global skills directory."
                                    color: root.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Item { Layout.fillWidth: true }
                                    ActionButton {
                                        objectName: "pmProfileSave"
                                        text: root.pmCreatingProfile ? "Create profile" : "Save profile"
                                        primary: true; dark: root.dark
                                        enabled: root.pmProfileEditable && pmProfileName.text.trim().length > 0
                                        onClicked: root.request("pm_profile_save", {profile: {
                                            id: root.pmCreatingProfile ? null : root.pmEditingProfileId,
                                            name: pmProfileName.text.trim(),
                                            instructions: pmProfilePrompt.text,
                                            skills: root.pmProfileSkillIds
                                        }, expected: root.copyValue(root.pmExpectedProfile)})
                                    }
                                }

                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                                Text { text: "This project's additions"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                Text {
                                    text: "These instructions and skills apply only to this project, in addition to its selected global profile."
                                    color: root.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                }
                                ScrollView {
                                    Layout.fillWidth: true; Layout.preferredHeight: 135; contentWidth: availableWidth; clip: true
                                    TextArea {
                                        id: pmProjectInstructions; width: parent.width; selectByMouse: true
                                        wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                        placeholderText: "Instructions specific to this project…"
                                        color: root.ink
                                    }
                                }
                                Text { text: "Additional project skills"; color: root.muted }
                                Repeater {
                                    model: root.pmSkillOptions(false)
                                    delegate: StateCheckBox {
                                        required property var modelData
                                        label: modelData.id + " (" + modelData.scope + ")"
                                        modified: checked !== ((root.pmSettings.project_skills || []).indexOf(modelData.id) >= 0)
                                        ToolTip.visible: hovered
                                        ToolTip.text: modelData.description
                                        checked: root.pmProjectSkillIds.indexOf(modelData.id) >= 0
                                        onClicked: root.togglePMSkill("project", modelData.id, checked)
                                        Layout.fillWidth: true
                                    }
                                }
                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                                Text { text: "Formal engineering checkpoints"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                StateSwitch {
                                    id: pmFormalCheckpoints
                                    objectName: "pmFormalCheckpoints"
                                    label: "Enable formal project-level checkpoints"
                                    modified: checked !== !!root.pmSettings.formal_checkpoints_enabled
                                }
                                Text {
                                    text: "The PM decides when to hold each selected review. A completed presentation ticket starts an interactive review; ticket work pauses until you give Go or No-Go."
                                    color: root.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                }
                                Repeater {
                                    model: root.checkpointOptions
                                    delegate: StateCheckBox {
                                        required property var modelData
                                        label: modelData.name
                                        enabled: pmFormalCheckpoints.checked
                                        checked: root.pmSelectedCheckpoints.indexOf(modelData.id) >= 0
                                        modified: checked !== ((root.pmSettings.formal_checkpoints || []).indexOf(modelData.id) >= 0)
                                        onClicked: root.togglePMCheckpoint(modelData.id, checked)
                                        Layout.fillWidth: true
                                    }
                                }
                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                                Text { text: "Autonomy mode"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                ComboBox {
                                    id: pmMode
                                    objectName: "pmMode"
                                    Layout.fillWidth: true
                                    model: ["YOLO (fully automated)", "Restricted"]
                                }
                                Text {
                                    text: (pmMode.currentIndex !== (root.pmSettings.mode === "fully_automated" ? 0 : 1) ? "Unsaved mode change. " : "") + (pmMode.currentIndex === 0
                                          ? "The Project Manager independently establishes goals, plans, and manages the project until complete."
                                          : "The Project Manager performs complete user-requested management operations, then waits for another instruction.")
                                    color: root.muted
                                    font.pixelSize: 12
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text { text: "Project Manager provider"; color: root.muted; Layout.preferredWidth: 180 }
                                    ComboBox { id: pmProvider; Layout.fillWidth: true; model: root.providerChoiceLabels() }
                                }

                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                                Text { text: "Scheduling"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text { text: "Maximum concurrent tickets"; color: root.muted; Layout.fillWidth: true }
                                    SpinBox {
                                        id: pmMaxConcurrent; from: 1; to: 2147483647; value: 4
                                        ToolTip.visible: hovered
                                        ToolTip.text: "Maximum tickets the Project Manager may run at once. Set this with your providers' actual concurrent-request capacity in mind, including any capacity you want to leave for Project Manager requests."
                                    }
                                }
                                StateSwitch { id: pmWaitCurrent; objectName: "pmWaitCurrent"; modified: checked !== !!root.pmSettings.wait_for_current_tickets; label: "Wait until all current tickets finish before starting more" }

                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                                Text { text: "Decision delegation"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                StateSwitch { id: pmAnswerQuestions; objectName: "pmAnswerQuestions"; modified: checked !== !!root.pmSettings.answer_ticket_questions; label: "Allow Project Manager to answer ticket questions" }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text { text: "When uncertain"; color: root.muted; Layout.preferredWidth: 150 }
                                    ComboBox {
                                        id: pmUncertainty
                                        Layout.fillWidth: true
                                        model: ["Make the best decision and continue", "Ask me"]
                                    }
                                }

                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                                Text { text: "Additional authority (changes apply after saving)"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                                StateSwitch { id: pmArchive; objectName: "pmArchive"; modified: checked !== !!root.pmSettings.allow_archive; label: "Allow archive/unarchive tickets" }
                                StateSwitch { id: pmDelete; objectName: "pmDelete"; modified: checked !== !!root.pmSettings.allow_delete; label: "Allow delete tickets" }

                                RowLayout {
                                    Layout.fillWidth: true
                                    Item { Layout.fillWidth: true }
                                    ActionButton { text: "Use global defaults"; dark: root.dark; onClicked: root.usePMDefaults() }
                                    ActionButton { text: "Save as global defaults"; dark: root.dark; onClicked: root.savePMDefaults() }
                                    ActionButton { text: "Save Project Manager settings"; primary: true; dark: root.dark; onClicked: root.savePMSettings() }
                                }
                                Item { Layout.preferredHeight: 30 }
                            }
                        }
                    }
                }
            }
            TeamManager {
                id: teamManager
                objectName: "teamManager"
                Layout.fillWidth: true
                Layout.fillHeight: true
                teams: root.validTeams()
                availableTools: root.availableTools
                onDiscoverToolsRequested: root.request("tool_catalog")
                dark: root.dark
                ink: root.ink
                muted: root.muted
                panel: root.panel
                borderColor: root.borderColor
                onSaveRequested: function(team, scope, expected) {
                    root.request("save_team", {team: team, scope: scope, expected: expected});
                }
            }
            Item {
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 25
                    spacing: 14
                    RowLayout {
                        Layout.fillWidth: true
                        ColumnLayout {
                            Layout.fillWidth: true
                            Text { text: "Provider Pool"; color: root.ink; font.pixelSize: 27; font.weight: Font.DemiBold }
                            Text { text: "Global, reusable provider/model configurations. Tickets and the Project Manager use the default unless another provider is explicitly assigned."; color: root.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        }
                        ActionButton {
                            text: "+ Add Provider"
                            primary: true
                            dark: root.dark
                            onClicked: providerDialog.loadProvider(null)
                        }
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                    Rectangle {
                        Layout.preferredWidth: Math.min(620, parent.width)
                        Layout.fillHeight: true
                        radius: 9
                        color: root.dark ? "#13202b" : "#f7f9fb"
                        border.color: root.borderColor
                        ListView {
                            anchors.fill: parent
                            anchors.margins: 12
                            clip: true
                            spacing: 10
                            model: root.providerEntries()
                            delegate: Rectangle {
                                required property var modelData
                                width: ListView.view.width
                                height: 126
                                radius: 8
                                color: root.dark ? "#1d2e3c" : "#ffffff"
                                border.color: modelData.id === root.providerPool.default_provider_id ? (root.dark ? "#8ad8bd" : "#247655") : root.borderColor
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    spacing: 5
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Text { text: modelData.id === root.providerPool.default_provider_id ? "★ " + modelData.name : modelData.name; color: root.ink; font.pixelSize: 15; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
                                        Text { text: modelData.id; color: root.muted; font.pixelSize: 10 }
                                    }
                                    Text { text: modelData.profile.model || "Use the single model listed by the endpoint"; color: root.ink; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
                                    Text { text: modelData.profile.base_url; color: root.muted; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideMiddle }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Item { Layout.fillWidth: true }
                                        ActionButton { objectName: "providerDefault-" + modelData.id; text: "Set default"; dark: root.dark; enabled: modelData.id !== root.providerPool.default_provider_id; onClicked: root.request("default_provider", {provider_id: modelData.id, expected: root.copyValue(modelData), expected_default: root.providerPool.default_provider_id}) }
                                        ActionButton { objectName: "providerEdit-" + modelData.id; text: "Edit"; dark: root.dark; onClicked: providerDialog.loadProvider(modelData) }
                                        ActionButton { objectName: "providerDelete-" + modelData.id; text: "Delete"; danger: true; dark: root.dark; onClicked: root.request("delete_provider", {provider_id: modelData.id, expected: root.copyValue(modelData), expected_default: root.providerPool.default_provider_id}) }
                                    }
                                }
                            }
                            Text {
                                anchors.centerIn: parent
                                visible: root.providerEntries().length === 0
                                text: "No providers configured."
                                color: root.muted
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
            ScrollView {
                clip: true
                ColumnLayout {
                    width: parent.width - 50; x: 25; y: 24; spacing: 14
                    Text { text: "Settings"; color: root.ink; font.pixelSize: 27; font.weight: Font.DemiBold }
                    Text { text: "Application behavior, operational limits, and project defaults. Provider-owned inference settings remain in the provider."; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    RowLayout { Text { text: "Save changes to"; color: root.muted } ComboBox { id: settingsScope; objectName: "settingsScope"; model: ["This project", "Global default"] } Item { Layout.fillWidth: true } ActionButton { objectName: "settingsReload"; text: "Reload settings"; dark: root.dark; onClicked: settingsReloadDialog.open() } ActionButton { text: "Advanced JSON"; dark: root.dark; onClicked: advancedDialog.loadDraft() } }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }

                    Text { text: "Behavior (changes apply after Save settings)"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                    StateSwitch { id: autonomySwitch; objectName: "autonomySwitch"; label: "Full tool autonomy"; modified: root.settingsEditorLoaded && checked !== (root.settingsEditorValues.autonomy === "full") }
                    Text { text: "Full autonomy applies to tool access. Explicit deny/ask command and tool rules still apply."; color: root.muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    StateSwitch { id: enforceDependenciesSwitch; objectName: "enforceDependenciesSwitch"; modified: root.settingsEditorLoaded && checked !== (root.settingsEditorValues.enforce_dependencies !== false); label: "Require dependencies to be Done before starting or resuming tickets" }
                    StateSwitch { id: mergeSwitch; objectName: "mergeSwitch"; modified: root.settingsEditorLoaded && checked !== !!root.settingsEditorValues.merge_on_completion; label: "Merge on completion; otherwise hold the candidate for inspection" }
                    StateSwitch { id: reasoningOpenSwitch; objectName: "reasoningOpenSwitch"; modified: root.settingsEditorLoaded && checked !== !!root.settingsEditorValues.open_reasoning_by_default; label: "Open reasoning blocks by default" }
                    StateSwitch { id: toolsOpenCheckBox; objectName: "toolsOpenCheckBox"; modified: root.settingsEditorLoaded && checked !== !!root.settingsEditorValues.open_tools_by_default; label: "Open tool blocks by default" }
                    StateSwitch { id: lightSwitch; objectName: "lightSwitch"; modified: root.settingsEditorLoaded && checked !== (root.settingsEditorValues.theme === "light"); label: "Light appearance" }
                    GridLayout {
                        columns: 2; Layout.fillWidth: true; rowSpacing: 11; columnSpacing: 18
                        Text { text: "Correction attempt limit"; color: root.muted; Layout.preferredWidth: 150 }
                        Input { id: correctionLimitField; objectName: "correctionLimitField"; dark: root.dark; Layout.fillWidth: true; inputMethodHints: Qt.ImhDigitsOnly; placeholderText: "Blank = unlimited" }
                        Text { text: "Command timeout (seconds)"; color: root.muted }
                        Input { id: shellTimeoutField; objectName: "shellTimeoutField"; dark: root.dark; Layout.fillWidth: true; inputMethodHints: Qt.ImhFormattedNumbersOnly; placeholderText: "Blank = no timeout" }
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                    Text { text: "Operational limits"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                    Text { text: "These limits belong to AgileCode, not your model provider. Blank optional limits mean no limit or no timeout."; color: root.muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    GridLayout {
                        columns: 2; Layout.fillWidth: true; rowSpacing: 10; columnSpacing: 18
                        Text { text: "Git timeout (seconds)"; color: root.muted }
                        Input { id: gitTimeoutField; objectName: "gitTimeoutField"; dark: root.dark; Layout.fillWidth: true; placeholderText: "Blank = no timeout" }
                        Text { text: "Stored shell log limit (MiB)"; color: root.muted }
                        Input { id: logRetentionField; dark: root.dark; Layout.fillWidth: true; placeholderText: "Blank = keep complete logs" }
                        Text { text: "Command preview (KiB)"; color: root.muted }
                        Input { id: commandPreviewField; dark: root.dark; Layout.fillWidth: true }
                        Text { text: "File read page (KiB)"; color: root.muted }
                        Input { id: filePageField; dark: root.dark; Layout.fillWidth: true }
                        Text { text: "Inline tool result (KiB)"; color: root.muted }
                        Input { id: toolInlineField; dark: root.dark; Layout.fillWidth: true }
                        Text { text: "Tool result preview (characters)"; color: root.muted }
                        Input { id: toolPreviewField; dark: root.dark; Layout.fillWidth: true }
                        Text { text: "Files examined per search"; color: root.muted }
                        Input { id: searchFilesField; dark: root.dark; Layout.fillWidth: true; placeholderText: "Blank = no file budget" }
                        Text { text: "Search time budget (seconds)"; color: root.muted }
                        Input { id: searchTimeField; dark: root.dark; Layout.fillWidth: true; placeholderText: "Blank = no time budget" }
                        Text { text: "Conversation messages per page"; color: root.muted }
                        Input { id: conversationPageField; dark: root.dark; Layout.fillWidth: true }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: "Default team"; color: root.muted; Layout.preferredWidth: 150 }
                        ComboBox { id: defaultTeam; Layout.fillWidth: true; model: root.validTeams().map(function(t) { return t.team.name + " / " + t.scope; }) }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: "Default process"; color: root.muted; Layout.preferredWidth: 150 }
                        ComboBox { id: defaultProcess; Layout.fillWidth: true; model: defaultTeam.currentIndex >= 0 && root.validTeams()[defaultTeam.currentIndex] ? root.validTeams()[defaultTeam.currentIndex].team.processes.map(function(p) { return p.name; }) : [] }
                    }
                    Label { text: "Python environment"; color: root.ink }
                    ComboBox { id: pythonEnvironmentField; objectName: "pythonEnvironmentField"; model: ["Automatic for Python projects", "Always create a worktree .venv", "Disabled"]; Layout.fillWidth: true }
                    Label { text: "Python interpreter"; color: root.ink }
                    TextField { id: pythonInterpreterField; objectName: "pythonInterpreterField"; placeholderText: "python3 or an absolute interpreter path"; Layout.fillWidth: true }
                    Label { text: "Worktree setup commands"; color: root.ink }
                    TextArea { id: setupCommandsField; objectName: "setupCommandsField"; placeholderText: "Optional: one command per line. Runs inside the worktree .venv.\nExample: python -m pip install -e '.[test]'"; Layout.fillWidth: true; wrapMode: TextEdit.Wrap; selectByMouse: true }
                    Text { text: "Required verification commands — one per line"; color: root.muted; font.pixelSize: 12 }
                    ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 100; TextArea { id: verifyField; color: root.ink; font.family: "monospace"; selectByMouse: true; placeholderText: "python -m pytest -q"; background: Rectangle { color: root.panel; radius: 7; border.color: root.borderColor } } }
                    RowLayout { ActionButton { objectName: "saveBasicSettingsButton"; text: settingsScope.currentIndex === 0 ? "Save settings" : "Save as global defaults"; primary: true; dark: root.dark; onClicked: root.saveBasicSettings() } ActionButton { text: "Use global defaults (Settings & Tools)"; dark: root.dark; onClicked: root.resetSettings() } ActionButton { text: "Create backup…"; dark: root.dark; onClicked: { pathDialog.operation = "backup"; pathField.text = root.projectPath + "/../AgileCode-backup.zip"; pathDialog.open(); } } }
                    Item { Layout.preferredHeight: 40 }
                }
            }
            ScrollView {
                clip: true
                ColumnLayout {
                    width: parent.width - 50; x: 25; y: 24; spacing: 14
                    Text { text: "Tools"; color: root.ink; font.pixelSize: 27; font.weight: Font.DemiBold }
                    Text { text: "Tool permissions, command rules, MCP servers, and discovered skills."; color: root.muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    RowLayout {
                        Text { text: "Save changes to"; color: root.muted }
                        ComboBox { id: toolsScope; objectName: "toolsScope"; model: ["This project", "Global default"] }
                        Item { Layout.fillWidth: true }
                        ActionButton { objectName: "toolsReload"; text: "Reload settings"; dark: root.dark; onClicked: settingsReloadDialog.open() }
                        ActionButton { text: "Discover tools"; dark: root.dark; onClicked: root.request("tool_catalog") }
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                    Text { text: "Command allow / ask / deny rules"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                    CommandRules { id: commandRules; objectName: "commandRules"; Layout.fillWidth: true; dark: root.dark; ink: root.ink; muted: root.muted }
                    Text { text: "Tool rules (JSON)"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                    Text { text: "Map tool names to allow, ask, or deny. Team tool access remains under Teams & processes."; color: root.muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    ScrollView {
                        Layout.fillWidth: true; Layout.preferredHeight: 115; contentWidth: availableWidth
                        TextArea { id: toolRulesText; objectName: "toolRulesText"; width: parent.width; color: root.ink; font.family: "monospace"; wrapMode: TextEdit.NoWrap; selectByMouse: true }
                    }
                    Text { text: "MCP server connections (JSON)"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                    Text { text: "Each MCP server can specify timeout_seconds and max_message_bytes. Null means no application-imposed limit."; color: root.muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    ScrollView {
                        Layout.fillWidth: true; Layout.preferredHeight: 135; contentWidth: availableWidth
                        TextArea { id: mcpServersText; objectName: "mcpServersText"; width: parent.width; color: root.ink; font.family: "monospace"; wrapMode: TextEdit.NoWrap; selectByMouse: true }
                    }
                    RowLayout {
                        Item { Layout.fillWidth: true }
                        ActionButton { text: "Use global defaults (Settings & Tools)"; dark: root.dark; onClicked: root.resetSettings() }
                        ActionButton { text: toolsScope.currentIndex === 0 ? "Save tool settings" : "Save as global defaults"; primary: true; dark: root.dark; onClicked: root.saveToolSettings() }
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                    Text { text: "Discovered skills"; color: root.ink; font.pixelSize: 18; font.weight: Font.DemiBold }
                    Text { text: "Skills can be enabled for members under Teams & processes."; color: root.muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    Repeater {
                        model: root.skills
                        delegate: Text { required property var modelData; Layout.fillWidth: true; text: modelData.error ? "ERROR · " + modelData.error : (modelData.id + " · " + (modelData.source || modelData.scope || "") + "\n" + markdownPresentation.plainText(modelData.description || "")); wrapMode: Text.WordWrap; color: modelData.error ? "#d6a385" : root.muted; font.pixelSize: 12 }
                    }
                    Item { Layout.preferredHeight: 40 }
                }
            }
        }
    }

    Drawer {
        id: inspector
        objectName: "ticketInspector"
        edge: Qt.RightEdge; width: root.inspectorWide ? root.width - 32 : Math.min(root.width - 160, 780); height: root.height - root.header.height - root.footer.height; y: root.header.height
        modal: false; interactive: false
        background: Rectangle { color: root.panel; border.color: root.borderColor }
        contentItem: ColumnLayout {
            spacing: 12
            RowLayout {
                Layout.fillWidth: true; Layout.margins: 18; Layout.bottomMargin: 0
                ColumnLayout { Layout.fillWidth: true; Text { text: root.detail.ticket ? root.detail.ticket.key + " · " + root.detail.ticket.state : "Ticket"; color: root.muted; font.pixelSize: 12 } Text { text: root.detail.ticket ? root.detail.ticket.title : "Loading…"; color: root.ink; font.pixelSize: 21; font.weight: Font.DemiBold; wrapMode: Text.WordWrap; Layout.fillWidth: true } }
                ActionButton {
                    text: root.inspectorWide ? "Restore width" : "Widen"
                    dark: root.dark
                    onClicked: root.inspectorWide = !root.inspectorWide
                }
                ActionButton { text: "Close"; dark: root.dark; onClicked: inspector.close() }
            }
            Flow {
                Layout.fillWidth: true; Layout.leftMargin: 18; Layout.rightMargin: 18; Layout.preferredHeight: childrenRect.height; spacing: 7
                ActionButton { text: "Ready"; dark: root.dark; visible: !!root.detail.ticket && root.detail.ticket.state === "Backlog"; onClicked: root.request("move", {ticket: root.selectedTicket, state: "Ready"}) }
                ActionButton { text: "Start"; primary: true; dark: root.dark; visible: !!root.detail.ticket && (root.detail.ticket.state === "Ready" || (root.detail.ticket.state === "In Progress" && (!root.detail.run || ["failed", "cancelled"].indexOf(root.detail.run.state) >= 0 || (root.detail.execution && root.detail.execution.can_restart_legacy)))) && !(root.detail.execution && root.detail.execution.can_resume); onClicked: root.request("start", {ticket: root.selectedTicket}) }
                ActionButton {
                    objectName: "ticketResumeExecution"
                    text: "Resume"
                    primary: true
                    dark: root.dark
                    visible: !!root.detail.ticket && root.detail.ticket.state === "In Progress" && !!root.detail.execution && !!root.detail.execution.can_resume
                    onClicked: root.request("resume_execution", {ticket: root.selectedTicket})
                }
                ActionButton { text: "Pause"; dark: root.dark; visible: !!root.detail.execution && !!root.detail.execution.can_pause; onClicked: root.request("pause", {ticket: root.selectedTicket}) }
                ActionButton { text: "Cancel run"; danger: true; dark: root.dark; visible: !!root.detail.execution && !!root.detail.execution.run_id; onClicked: cancelDialog.open() }
                ActionButton { text: "Ticket diff"; dark: root.dark; enabled: !!root.detail.run; onClicked: root.request("diff", {ticket: root.selectedTicket}) }
                ActionButton { text: "Export"; dark: root.dark; onClicked: { pathDialog.operation = "export"; pathField.text = root.projectPath + "/../" + (root.detail.ticket ? root.detail.ticket.key : "ticket") + ".json"; pathDialog.open(); } }
            }
            Repeater {
                model: root.detail.waits || []
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true; Layout.leftMargin: 18; Layout.rightMargin: 18; implicitHeight: waitColumn.implicitHeight + 22
                    color: root.dark ? "#313126" : "#fff4dc"; radius: 8; border.color: "#907849"
                    ColumnLayout {
                        id: waitColumn; anchors.fill: parent; anchors.margins: 11
                        Text { text: modelData.kind === "question" ? "QUESTION — SESSION PAUSED" : "TOOL APPROVAL"; color: root.dark ? "#e1c994" : "#705923"; font.pixelSize: 10; font.weight: Font.Bold }
                        Text { text: modelData.kind === "question" ? markdownPresentation.plainText(modelData.prompt).slice(0, 2200) : modelData.prompt.slice(0, 2200); color: root.ink; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true; font.pixelSize: 12; maximumLineCount: 10; elide: Text.ElideRight }
                        RowLayout {
                            ActionButton { text: "Answer…"; primary: true; dark: root.dark; visible: modelData.kind === "question"; onClicked: { root.pendingQuestion = modelData.id; answerText.clear(); questionText.sourceText = modelData.prompt; answerDialog.open(); } }
                            ActionButton { text: "Approve"; primary: true; dark: root.dark; visible: modelData.kind === "approval"; onClicked: root.request("answer", {id: modelData.id, answer: "approve"}) }
                            ActionButton { text: "Deny"; dark: root.dark; visible: modelData.kind === "approval"; onClicked: root.request("answer", {id: modelData.id, answer: "deny"}) }
                        }
                    }
                }
            }
            TabBar {
                id: inspectTabs
                objectName: "inspectorTabs"
                Layout.fillWidth: true
                Repeater { model: ["Overview", "Steps"]; delegate: TabButton { required property string modelData; text: modelData; font.pixelSize: 12 } }
            }
            StackLayout {
                currentIndex: inspectTabs.currentIndex; Layout.fillWidth: true; Layout.fillHeight: true; Layout.leftMargin: 18; Layout.rightMargin: 18; Layout.bottomMargin: 14
                ScrollView {
                    id: ticketOverviewScroll
                    objectName: "ticketOverviewScroll"
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    ColumnLayout {
                        width: ticketOverviewScroll.availableWidth
                        spacing: 14
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "TICKET DESCRIPTION"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
                            Item { Layout.fillWidth: true }
                            ActionButton {
                                objectName: "ticketDescriptionToggle"
                                text: root.ticketDescriptionExpanded ? "Collapse" : "Expand"
                                dark: root.dark
                                visible: !!root.detail.ticket && root.detail.ticket.description.length > 0
                                onClicked: root.ticketDescriptionExpanded = !root.ticketDescriptionExpanded
                            }
                        }
                        Rectangle {
                            objectName: "ticketDescriptionPreviewCard"
                            Layout.fillWidth: true
                            Layout.preferredHeight: root.ticketDescriptionExpanded
                                ? Math.max(118, ticketDescriptionPreview.implicitHeight + 20) : 118
                            color: root.dark ? "#101923" : "#f7f9fb"
                            radius: 7
                            border.color: root.borderColor
                            clip: true
                            Text {
                                id: ticketDescriptionPreview
                                objectName: "ticketDescriptionPreview"
                                anchors.fill: parent
                                anchors.margins: 10
                                text: root.detail.ticket && root.detail.ticket.description.length > 0 ? root.detail.ticket.description : "No description."
                                textFormat: Text.MarkdownText
                                color: root.detail.ticket && root.detail.ticket.description.length > 0 ? root.ink : root.muted
                                wrapMode: Text.WordWrap
                                font.pixelSize: 14
                                maximumLineCount: root.ticketDescriptionExpanded ? 2147483647 : 6
                                elide: root.ticketDescriptionExpanded ? Text.ElideNone : Text.ElideRight
                                onLinkActivated: function(link) { Qt.openUrlExternally(link); }
                            }
                        }
                        RowLayout {
                            visible: !!root.detail.source_discussion
                            Layout.fillWidth: true
                            Text { text: root.detail.source_discussion ? "SOURCE DISCUSSION · " + root.detail.source_discussion.title : ""; color: root.muted; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
                            ActionButton { text: "Open discussion"; dark: root.dark; onClicked: { var source = root.detail.source_discussion; inspector.close(); root.currentPage = 1; if (source.archived) showArchivedDiscussions.checked = true; root.selectDiscussion(source); root.refreshDiscussions(); } }
                        }
                        Text { text: root.detail.ticket ? "Team: " + root.teamDisplay(root.detail.ticket.team_ref) : ""; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        Text { text: root.detail.ticket ? "Process: " + root.processDisplay(root.detail.ticket.team_ref, root.detail.ticket.process_id) : ""; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        Text { text: root.detail.ticket ? "Provider: " + root.providerDisplay(root.detail.ticket.provider_id) : ""; color: root.muted; font.pixelSize: 12 }
                        Text { text: root.detail.run ? "Execution: " + root.detail.run.state + "\n" + (root.detail.run.error || "") + (root.detail.execution && root.detail.execution.deliverable_notice ? "\n" + root.detail.execution.deliverable_notice : "") + "\n\nBranch: " + root.detail.run.branch + "\nBase: " + root.detail.run.base_oid + "\nWorktree: " + root.detail.run.workspace : "No run yet."; color: root.muted; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true; font.pixelSize: 12 }
                        RowLayout {
                            ActionButton { text: "Edit ticket…"; dark: root.dark; onClicked: { editTitle.text = root.detail.ticket.title; editDescription.text = root.detail.ticket.description; editEpicId.text = root.detail.ticket.epic_id || ""; editProvider.currentIndex = root.providerChoiceIndex(root.detail.ticket.provider_id); editTicketDialog.open(); } }
                            ActionButton {
                                objectName: "ticketArchive"
                                text: root.detail.ticket && root.detail.ticket.archived ? "Unarchive" : "Archive"
                                dark: root.dark
                                enabled: !!root.detail.ticket && (root.detail.ticket.archived || root.detail.ticket.state !== "In Progress")
                                onClicked: root.request("archive", {ticket: root.selectedTicket, archived: !root.detail.ticket.archived})
                            }
                            ActionButton { objectName: "ticketCancel"; text: "Cancel ticket"; danger: true; dark: root.dark; visible: !!root.detail.ticket && root.detail.ticket.state !== "Cancelled" && root.detail.ticket.state !== "Done"; onClicked: root.request("move", {ticket: root.selectedTicket, state: "Cancelled"}) }
                            ActionButton { objectName: "ticketDelete"; text: "Delete"; danger: true; dark: root.dark; visible: !!root.detail.ticket && root.detail.ticket.state !== "Done"; onClicked: deleteTicketDialog.open() }
                            ActionButton { objectName: "ticketReopen"; text: "Reopen"; dark: root.dark; visible: !!root.detail.ticket && (root.detail.ticket.state === "Done" || root.detail.ticket.state === "Cancelled"); onClicked: root.request("move", {ticket: root.selectedTicket, state: "Backlog"}) }
                        }
                        Text { text: "NOTES"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
                        Repeater {
                            model: root.detail.notes || []
                            delegate: ColumnLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 4
                                Text {
                                    text: (modelData.author === "project_manager" ? "Project Manager" : "You")
                                          + " · " + modelData.created.slice(0, 16).replace("T", " ") + " UTC"
                                    color: root.muted
                                    font.pixelSize: 11
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.text || ""
                                    textFormat: Text.PlainText
                                    color: root.ink
                                    font.pixelSize: 13
                                    wrapMode: Text.WrapAnywhere
                                }
                                Rectangle { Layout.fillWidth: true; height: 1; color: root.borderColor }
                            }
                        }
                        Text {
                            visible: (root.detail.notes || []).length === 0
                            text: "No notes yet."
                            color: root.muted
                            font.pixelSize: 12
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 88
                            radius: 7
                            color: root.dark ? "#101923" : "#f7f9fb"
                            border.color: root.borderColor
                            TextArea {
                                id: ticketNoteInput
                                objectName: "ticketNoteInput"
                                anchors.fill: parent
                                anchors.margins: 7
                                textFormat: TextEdit.PlainText
                                wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                color: root.ink
                                font.pixelSize: 13
                                placeholderText: "Add a note to this ticket…"
                                enabled: !!root.detail.ticket && !root.ticketNoteBusy
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Item { Layout.fillWidth: true }
                            ActionButton {
                                objectName: "ticketNoteAdd"
                                text: root.ticketNoteBusy ? "Saving…" : "Add note"
                                dark: root.dark
                                enabled: !!root.detail.ticket && !root.ticketNoteBusy
                                         && ticketNoteInput.text.trim().length > 0
                                onClicked: {
                                    var noteText = ticketNoteInput.text.trim();
                                    if (!noteText.length) return;
                                    root.ticketNoteBusy = true;
                                    root.request("ticket_note", {ticket: root.selectedTicket, text: noteText});
                                }
                            }
                        }
                        Text { text: "DEPENDENCIES"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
                        Repeater { model: root.detail.dependencies || []; delegate: RowLayout { required property var modelData; Text { text: modelData.key + " · " + modelData.title; color: root.ink; Layout.fillWidth: true; elide: Text.ElideRight } ActionButton { text: "Remove"; dark: root.dark; onClicked: root.request("remove_dependency", {ticket: root.selectedTicket, depends_on: modelData.id}) } } }
                        RowLayout { Input { id: dependencyField; dark: root.dark; Layout.fillWidth: true; placeholderText: "Dependency ticket key, e.g. T-002" } ActionButton { text: "Add"; dark: root.dark; onClicked: root.request("dependency", {ticket: root.selectedTicket, depends_on: dependencyField.text}) } }
                    }
                }
                Item {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    ColumnLayout {
                        id: ticketStepsListPage
                        objectName: "ticketStepsListPage"
                        anchors.fill: parent
                        visible: !root.stepConversationOpen
                        ListView {
                            id: stepAttemptsList
                            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 9
                            model: root.detail.attempts || []
                            delegate: Rectangle {
                                id: attemptCard
                                required property var modelData
                                readonly property bool hasStepOutput: !!modelData.result && typeof modelData.result.output === "string"
                                readonly property bool outputExpanded: root.expandedStepOutputs[modelData.id] === true
                                readonly property bool hasStepDiff: !!modelData.result
                                readonly property bool diffExpanded: root.expandedStepDiffs[modelData.id] === true
                                readonly property var diffData: root.stepDiffCache[modelData.id] || ({loading: true, changed: false, text: "", error: ""})
                                width: ListView.view.width
                                height: attemptColumn.implicitHeight + 24
                                radius: 8
                                color: root.dark ? "#1d2e3c" : "#edf3f7"
                                border.color: root.borderColor

                                ColumnLayout {
                                    id: attemptColumn
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 12
                                    spacing: 5

                                    Item {
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: 71
                                        ColumnLayout {
                                            anchors.fill: parent
                                            spacing: 5
                                            RowLayout {
                                                Layout.fillWidth: true
                                                Text {
                                                    id: stepTitle
                                                    Layout.fillWidth: true
                                                    text: modelData.step_id.replace(/_/g," ") + " · attempt " + modelData.number
                                                    color: stepTitleMouse.containsMouse ? (root.dark ? "#8ad8bd" : "#247655") : root.ink
                                                    font.pixelSize: 13
                                                    font.weight: Font.DemiBold
                                                    elide: Text.ElideRight
                                                    MouseArea {
                                                        id: stepTitleMouse
                                                        anchors.fill: parent
                                                        hoverEnabled: true
                                                        cursorShape: Qt.PointingHandCursor
                                                        onClicked: root.selectSession(modelData.session_id)
                                                    }
                                                }
                                                Text { text: modelData.result ? modelData.result.status : modelData.status; color: modelData.result && modelData.result.status !== "PASS" ? (root.dark ? "#ddb08a" : "#8b5a20") : (root.dark ? "#8ad8bd" : "#247655"); font.pixelSize: 11 }
                                            }
                                            Text { text: modelData.member.name + " / " + modelData.model.model + " · " + modelData.phase; color: root.muted; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
                                            Text { text: modelData.result ? markdownPresentation.plainText(modelData.result.summary) : "Open session to inspect progress and prompts."; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 14
                                        ToolButton {
                                            objectName: "stepOutputToggle"
                                            visible: attemptCard.hasStepOutput
                                            text: (attemptCard.outputExpanded ? "▾" : "▸") + " Step Output"
                                            font.pixelSize: 12
                                            palette.buttonText: root.muted
                                            Accessible.name: "Step Output"
                                            Accessible.description: attemptCard.outputExpanded ? "Collapse step output" : "Expand step output"
                                            onClicked: {
                                                var updated = Object.assign({}, root.expandedStepOutputs);
                                                updated[attemptCard.modelData.id] = !attemptCard.outputExpanded;
                                                root.expandedStepOutputs = updated;
                                            }
                                        }
                                        ToolButton {
                                            objectName: "stepDiffToggle"
                                            visible: attemptCard.hasStepDiff
                                            text: (attemptCard.diffExpanded ? "▾" : "▸") + " Step Diff"
                                            font.pixelSize: 12
                                            palette.buttonText: root.muted
                                            Accessible.name: "Step Diff"
                                            Accessible.description: attemptCard.diffExpanded ? "Collapse step diff" : "Expand step diff"
                                            onClicked: root.toggleStepDiff(attemptCard.modelData.id)
                                        }
                                        Item { Layout.fillWidth: true }
                                        ActionButton {
                                            objectName: "deleteStepAttempt"
                                            text: "Delete attempt"
                                            dark: root.dark
                                            danger: true
                                            visible: attemptCard.modelData.phase === "development"
                                                     && !!root.detail.run && !root.detail.run.final_oid
                                                     && !!root.detail.ticket && root.detail.ticket.state !== "Done"
                                            onClicked: {
                                                root.pendingDeleteAttempt = {
                                                    id: attemptCard.modelData.id,
                                                    step: attemptCard.modelData.step_id.replace(/_/g, " "),
                                                    number: attemptCard.modelData.number
                                                };
                                                deleteAttemptDialog.open();
                                            }
                                        }
                                    }
                                    Loader {
                                        id: stepOutputLoader
                                        active: attemptCard.hasStepOutput && attemptCard.outputExpanded
                                        visible: active
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: item ? item.implicitHeight : 0
                                        sourceComponent: Component {
                                            Rectangle {
                                                implicitHeight: Math.max(70, Math.min(400, outputText.contentHeight + 20))
                                                radius: 6
                                                color: root.dark ? "#101923" : "#ffffff"
                                                border.color: root.borderColor
                                                ScrollView {
                                                    id: outputScroll
                                                    anchors.fill: parent
                                                    anchors.margins: 10
                                                    clip: true
                                                    contentWidth: availableWidth
                                                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                                    TextArea {
                                                        id: outputText
                                                        width: outputScroll.availableWidth
                                                        text: attemptCard.modelData.result ? attemptCard.modelData.result.output : ""
                                                        textFormat: TextEdit.PlainText
                                                        readOnly: true
                                                        selectByMouse: true
                                                        wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                                        color: root.ink
                                                        font.pixelSize: 12
                                                        padding: 0
                                                        background: null
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Loader {
                                        id: stepDiffLoader
                                        active: attemptCard.hasStepDiff && attemptCard.diffExpanded
                                        visible: active
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: item ? item.implicitHeight : 0
                                        sourceComponent: Component {
                                            StepDiffView {
                                                sourceText: attemptCard.diffData.text
                                                changed: attemptCard.diffData.changed
                                                loading: attemptCard.diffData.loading
                                                error: attemptCard.diffData.error
                                                dark: root.dark
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        Text { text: "Select an attempt title to open its conversation. Step Output and Step Diff expand here."; color: root.muted; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    }
                    ColumnLayout {
                        id: ticketStepConversationPage
                        objectName: "ticketStepConversationPage"
                        anchors.fill: parent
                        visible: root.stepConversationOpen
                        RowLayout {
                            Layout.fillWidth: true
                            ToolButton {
                                objectName: "backToTicketSteps"
                                text: "← Steps"
                                font.pixelSize: 13
                                palette.buttonText: root.ink
                                Accessible.name: "Back to steps"
                                onClicked: root.showStepsList()
                            }
                            Text {
                                Layout.fillWidth: true
                                text: {
                                    var attempt = (root.detail.attempts || []).find(function(item) {
                                        return item.session_id === root.selectedSession;
                                    });
                                    return attempt ? (String(attempt.step_id || "Step").replace(/_/g, " ") +
                                        " · attempt " + attempt.number +
                                        (attempt.member ? " · " + attempt.member.name : "")) : "Step conversation";
                                }
                                color: root.ink
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            ActionButton {
                                objectName: "ticketStopGeneration"
                                text: "Stop current response"
                                danger: true
                                dark: root.dark
                                visible: !!root.detail.execution && !!root.detail.execution.can_pause
                                enabled: !!root.activeConversationTurns[root.selectedSession]
                                onClicked: root.stopConversation("stop_generation", {ticket: root.selectedTicket}, root.selectedSession)
                            }
                         }
                        ActionButton {
                            text: "Load 200 older messages"
                            dark: root.dark
                            visible: root.selectedSession.length > 0 && root.conversationHasOlder
                            enabled: root.conversationOlderRequestId.length === 0
                            onClicked: root.loadOlderConversation()
                        }
                        ConversationNavigation {
                            Layout.fillWidth: true
                            conversation: conversationView
                            dark: root.dark
                            visible: root.selectedSession.length > 0
                        }
                        ConversationView {
                            id: conversationView
                            locallyAuthoredInputIds: root.authoredInputIds
                            presentationScope: root.projectPath
                            ticketConversation: true
                            Layout.fillWidth: true; Layout.fillHeight: true
                            sessionId: root.selectedSession
                            messages: root.transcript
                            submittedMessages: root.submissionsFor(sessionId)
                            onDraftRestoreRequested: function(identity) { root.restoreConversationDraft(identity); }
                            dark: root.dark
                            reasoningExpandedByDefault: !!root.settings.open_reasoning_by_default
                            toolsExpandedByDefault: !!root.settings.open_tools_by_default
                            assistantName: {
                                var attempt = (root.detail.attempts || []).find(function(item) { return item.session_id === root.selectedSession; });
                                return attempt && attempt.member ? attempt.member.name : "Assistant";
                            }
                            interrupted: !!root.detail.run && ["paused", "failed", "cancelled", "needs_review"].indexOf(root.detail.run.state) >= 0
                        }
                        Label {
                            objectName: "ticketFeedbackFollowup"
                            Layout.fillWidth: true
                            visible: (root.detail.pending_feedback || []).length > 0
                            text: "Saved corrections need follow-up because the run finished:\n" +
                                  (root.detail.pending_feedback || []).map(function(item) { return item.text; }).join("\n\n")
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: root.ink
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            ScrollView {
                                id: ticketCorrectionComposer
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.min(110, Math.max(42, ticketCorrectionInput.contentHeight + 18))
                                contentWidth: Math.max(0, width - 14)
                                clip: true
                                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                TextArea {
                                    id: ticketCorrectionInput
                                    objectName: "ticketCorrectionInput"
                                    property int draftRevision: 0
                                    onTextChanged: draftRevision += 1
                                    width: Math.max(0, ticketCorrectionComposer.width - 14)
                                    placeholderText: "Correct or redirect the current ticket work…"
                                    wrapMode: TextEdit.WrapAtWordBoundaryOrAnywhere
                                    selectByMouse: true
                                    padding: 9
                                    font.pixelSize: 13
                                    color: root.ink
                                    placeholderTextColor: root.muted
                                    selectionColor: "#396858"
                                    background: Rectangle {
                                        color: root.dark ? "#101c27" : "white"
                                        radius: 7
                                        border.color: ticketCorrectionInput.activeFocus ? (root.dark ? "#8ad8bd" : "#247655") : root.borderColor
                                    }
                                    Keys.onReturnPressed: function(event) {
                                        if (!(event.modifiers & Qt.ShiftModifier) && ticketCorrectionSend.enabled) {
                                            ticketCorrectionSend.clicked();
                                            event.accepted = true;
                                        } else {
                                            event.accepted = false;
                                        }
                                    }
                                }
                            }
                            ActionButton {
                                id: ticketCorrectionSend
                                objectName: "ticketCorrectionSend"
                                property bool conversationActive: !!root.activeConversationTurns[root.selectedSession]
                                text: conversationActive ? "Interrupt & correct" : "Send correction"
                                primary: true
                                dark: root.dark
                                enabled: root.selectedSession.length > 0 && !!root.detail.execution && !!root.detail.execution.run_id && ticketCorrectionInput.text.trim().length > 0
                                onClicked: {
                                    root.submitConversation("feedback", {ticket: root.selectedTicket, interrupt: true},
                                        ticketCorrectionInput, root.selectedSession, root.selectedTicket);
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Dialog {
        id: epicsDialog
        objectName: "epicsDialog"
        anchors.centerIn: parent
        width: Math.min(root.width - 120, 780)
        height: Math.min(root.height - 120, 620)
        modal: true
        title: "Epics"
        contentItem: ColumnLayout {
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                Text { text: "All epics, including those without tickets"; color: root.muted; Layout.fillWidth: true }
                ActionButton {
                    objectName: "newEpicButton"; text: "+ New epic"; primary: true; dark: root.dark
                    onClicked: { createEpicIdField.text = ""; newEpicTitle.text = ""; newEpicDescription.text = ""; newEpicCriteria.text = ""; newEpicDialog.open(); }
                }
            }
            ListView {
                objectName: "epicsList"
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true; spacing: 8
                model: root.epics
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var modelData
                    objectName: "epicRow-" + modelData.id
                    width: ListView.view.width
                    text: modelData.id + " · " + modelData.title + "\n" + modelData.status + " · " + (modelData.completed_count || 0) + " / " + modelData.ticket_count + " tickets complete"
                    onClicked: root.openEpic(modelData.id)
                }
                Text { anchors.centerIn: parent; visible: parent.count === 0; text: "No epics yet. Create an epic to group related work."; color: root.muted }
            }
            ActionButton { text: "Close"; dark: root.dark; Layout.alignment: Qt.AlignRight; onClicked: epicsDialog.close() }
        }
    }
    Dialog {
        id: newEpicDialog
        objectName: "newEpicDialog"
        anchors.centerIn: parent
        width: Math.min(root.width - 120, 650)
        modal: true
        title: "Create an epic"
        closePolicy: root.epicCreateBusy ? Popup.NoAutoClose : Popup.CloseOnEscape
        contentItem: ColumnLayout {
            spacing: 10
            Label { text: "Epic ID"; color: root.muted }
            Input { id: createEpicIdField; objectName: "createEpicIdField"; dark: root.dark; Layout.fillWidth: true; placeholderText: "e.g. SEARCH"; enabled: !root.epicCreateBusy }
            Label { text: "Title"; color: root.muted }
            Input { id: newEpicTitle; objectName: "newEpicTitle"; dark: root.dark; Layout.fillWidth: true; enabled: !root.epicCreateBusy }
            Label { text: "Purpose and scope"; color: root.muted }
            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 100; TextArea { id: newEpicDescription; objectName: "newEpicDescription"; wrapMode: TextEdit.Wrap; selectByMouse: true; enabled: !root.epicCreateBusy } }
            Label { text: "Completion criteria"; color: root.muted }
            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 100; TextArea { id: newEpicCriteria; objectName: "newEpicCriteria"; wrapMode: TextEdit.Wrap; selectByMouse: true; enabled: !root.epicCreateBusy } }
            RowLayout {
                Layout.fillWidth: true
                ActionButton { text: "Cancel"; dark: root.dark; enabled: !root.epicCreateBusy; onClicked: newEpicDialog.close() }
                Item { Layout.fillWidth: true }
                ActionButton {
                    objectName: "createEpic"; text: root.epicCreateBusy ? "Creating…" : "Create epic"; primary: true; dark: root.dark
                    enabled: !root.epicCreateBusy && createEpicIdField.text.trim().length > 0 && newEpicTitle.text.trim().length > 0
                    onClicked: {
                        root.epicCreateBusy = true;
                        root.request("epic_create", {epic_id: createEpicIdField.text.trim(), title: newEpicTitle.text.trim(), description: newEpicDescription.text, completion_criteria: newEpicCriteria.text});
                    }
                }
            }
        }
    }
    Dialog {
        id: epicDeleteDialog
        objectName: "epicDeleteDialog"
        anchors.centerIn: parent
        width: Math.min(root.width - 120, 580)
        modal: true
        title: "Delete epic " + (root.pendingDeleteEpic.id || "") + "?"
        closePolicy: root.epicDeleteBusy ? Popup.NoAutoClose : Popup.CloseOnEscape
        contentItem: ColumnLayout {
            spacing: 16
            Label {
                text: "Delete this epic and remove its ticket associations? All tickets keep their keys, work, history, dependencies, and execution state. The deleted epic ID stays reserved and cannot be reused."
                wrapMode: Text.WordWrap; Layout.fillWidth: true; color: root.ink
            }
            RowLayout {
                Layout.fillWidth: true
                ActionButton { objectName: "cancelDeleteEpic"; text: "Cancel"; dark: root.dark; enabled: !root.epicDeleteBusy; onClicked: epicDeleteDialog.close() }
                Item { Layout.fillWidth: true }
                ActionButton {
                    objectName: "confirmDeleteEpic"; text: root.epicDeleteBusy ? "Deleting…" : "Delete epic"; danger: true; dark: root.dark; enabled: !root.epicDeleteBusy
                    onClicked: { root.epicDeleteBusy = true; root.request("epic_delete", {epic_id: root.pendingDeleteEpic.id, revision: root.pendingDeleteEpic.revision}); }
                }
            }
        }
    }
    Dialog {
        id: epicDialog
        objectName: "epicDetailsDialog"
        anchors.centerIn: parent
        width: Math.min(root.width - 120, 650)
        height: Math.min(root.height - 120, 710)
        modal: true
        title: root.epicDetail.epic ? "Epic · " + root.epicDetail.epic.id : "Epic"
        contentItem: ColumnLayout {
            spacing: 9
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: root.epicDetail.epic ? root.epicDetail.epic.id : ""
                    color: root.muted; font.pixelSize: 12; font.weight: Font.DemiBold
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: (root.epicDetail.completed_count || 0) + " / " +
                        (root.epicDetail.ticket_count || 0) + " tickets complete"
                    color: root.muted; font.pixelSize: 12
                }
            }
            Text { text: "TITLE"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
            Input {
                id: epicTitleField
                objectName: "epicTitleField"
                dark: root.dark
                Layout.fillWidth: true
                readOnly: !root.epicEditing
                selectByMouse: true
            }
            Text { text: "PURPOSE AND SCOPE"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
            ScrollView {
                id: epicDescriptionScroll
                Layout.fillWidth: true
                Layout.preferredHeight: 105
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                TextArea {
                    id: epicDescriptionField
                objectName: "epicDescriptionField"
                    width: epicDescriptionScroll.availableWidth
                    color: root.ink
                    readOnly: !root.epicEditing
                    selectByMouse: true
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                }
            }
            Text { text: "COMPLETION CRITERIA"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
            ScrollView {
                id: epicCriteriaScroll
                Layout.fillWidth: true
                Layout.preferredHeight: 105
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                TextArea {
                    id: epicCriteriaField
                objectName: "epicCriteriaField"
                    width: epicCriteriaScroll.availableWidth
                    color: root.ink
                    readOnly: !root.epicEditing
                    selectByMouse: true
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Text { text: "STATUS"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
                ComboBox {
                    id: epicStatusField
                objectName: "epicStatusField"
                    Layout.fillWidth: true
                    model: ["Active", "Completed", "Archived"]
                    enabled: root.epicEditing
                }
            }
            Text { text: "ASSOCIATED TICKETS"; color: root.muted; font.pixelSize: 10; font.letterSpacing: 1 }
            ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: root.epicDetail.tickets || []
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var modelData
                    width: ListView.view.width
                    text: modelData.key + " · " + modelData.title + " — " + modelData.state +
                        (modelData.archived ? " (archived)" : "")
                    onClicked: {
                        epicDialog.close();
                        root.openTicket(modelData.id);
                    }
                }
                Text {
                    anchors.centerIn: parent
                    visible: parent.count === 0
                    text: "No tickets in this epic."
                    color: root.muted
                    font.pixelSize: 12
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton {
                    objectName: "deleteEpic"; text: "Delete epic"; danger: true; dark: root.dark
                    visible: !root.epicEditing
                    onClicked: { root.pendingDeleteEpic = root.copyValue(root.epicDetail.epic); epicDeleteDialog.open(); }
                }
                ActionButton {
                    objectName: "editEpic"; text: "Edit"; dark: root.dark
                    visible: !root.epicEditing
                    onClicked: root.epicEditing = true
                }
                ActionButton {
                    text: "Cancel"; dark: root.dark
                    visible: root.epicEditing
                    onClicked: { root.epicEditing = false; root.loadEpicEditor(); }
                }
                ActionButton {
                    text: "Save"; primary: true; dark: root.dark
                    visible: root.epicEditing
                    enabled: epicTitleField.text.trim().length > 0
                    onClicked: root.request("epic_edit", {
                        epic_id: root.epicDetail.epic.id,
                        revision: root.epicDetail.epic.revision,
                        title: epicTitleField.text,
                        description: epicDescriptionField.text,
                        completion_criteria: epicCriteriaField.text,
                        status: epicStatusField.currentText
                    })
                }
                ActionButton {
                    text: "Close"; dark: root.dark
                    onClicked: epicDialog.close()
                }
            }
        }
    }
    Dialog {
        id: newTicketDialog; anchors.centerIn: parent; width: 670; modal: true; title: "Create a ticket"
        onOpened: {
            newTitle.text = root.pendingDraftTitle
            newDescription.text = root.pendingDraftDescription
            newEpicId.text = ""
            newReady.checked = false
            newProvider.currentIndex = 0
            newMergePolicy.currentIndex = 0
            newTeam.currentIndex = Math.max(0, root.validTeams().findIndex(function(t) { return t.ref === root.settings.default_team; }))
            Qt.callLater(function() {
                var team = root.validTeams()[newTeam.currentIndex]
                if (team)
                    newProcess.currentIndex = Math.max(0, team.team.processes.findIndex(function(p) { return p.id === root.settings.default_process; }))
                else
                    newProcess.currentIndex = -1
            })
        }
        contentItem: ColumnLayout {
            spacing: 13
            Text { visible: root.pendingSourceDiscussion.length > 0; text: "Source discussion: " + root.pendingSourceDiscussionTitle; color: root.muted; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Input { id: newTitle; dark: root.dark; Layout.fillWidth: true; placeholderText: "Ticket title" }
            Input { id: newEpicId; dark: root.dark; Layout.fillWidth: true; placeholderText: "Epic ID (optional, e.g. AgentGUIInt)" }
            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 210; TextArea { id: newDescription; selectByMouse: true; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap; color: root.ink; placeholderText: "Markdown supported. Describe the objective, scope, constraints and known expectations." } }
            ComboBox {
                id: newTeam
                Layout.fillWidth: true
                model: root.validTeams().map(function(t) { return t.team.name + " / " + t.scope; })
                onActivated: newProcess.currentIndex = 0
            }
            ComboBox { id: newProcess; Layout.fillWidth: true; model: root.validTeams()[newTeam.currentIndex] ? root.validTeams()[newTeam.currentIndex].team.processes.map(function(p) { return p.name; }) : [] }
            RowLayout { Layout.fillWidth: true; Text { text: "Provider"; color: root.muted; Layout.preferredWidth: 100 } ComboBox { id: newProvider; Layout.fillWidth: true; model: root.providerChoiceLabels() } }
            StateCheckBox { id: newReady; label: "Create in Ready (does not start execution)" }
            RowLayout { Text { text: "Merge policy"; color: root.muted } ComboBox { id: newMergePolicy; Layout.fillWidth: true; model: ["Use project setting", "Inspect before merge", "Merge on completion"] } }
            RowLayout {
                Item { Layout.fillWidth: true }
                ActionButton { text: "Cancel"; dark: root.dark; onClicked: newTicketDialog.close() }
                ActionButton { text: "Create ticket"; primary: true; dark: root.dark; enabled: newTitle.text.trim().length > 0 && newTeam.currentIndex >= 0 && newProcess.currentIndex >= 0; onClicked: { var bundle = root.validTeams()[newTeam.currentIndex]; root.request("create", {title: newTitle.text, description: newDescription.text, team_ref: bundle.ref, process_id: bundle.team.processes[newProcess.currentIndex].id, provider_id: root.providerChoiceId(newProvider.currentIndex), epic_id: newEpicId.text.trim() || null, ready: newReady.checked, merge_auto: newMergePolicy.currentIndex === 0 ? null : newMergePolicy.currentIndex === 2, source_discussion_id: root.pendingSourceDiscussion || null}); } }
            }
        }
    }
    Dialog {
        id: discussionRenameDialog; anchors.centerIn: parent; width: 520; modal: true; title: "Rename discussion"
        standardButtons: Dialog.Save | Dialog.Cancel
        contentItem: ColumnLayout { Input { id: discussionRenameText; dark: root.dark; Layout.fillWidth: true; placeholderText: "Discussion title" } }
        onAccepted: if (root.selectedDiscussion.id) root.request("discussion_rename", {discussion: root.selectedDiscussion.id, title: discussionRenameText.text})
    }
    Dialog {
        id: editTicketDialog; anchors.centerIn: parent; width: 650; modal: true; title: "Edit ticket"
        standardButtons: Dialog.Save | Dialog.Cancel
        contentItem: ColumnLayout {
            Input { id: editTitle; dark: root.dark; Layout.fillWidth: true }
            Input { id: editEpicId; dark: root.dark; Layout.fillWidth: true; placeholderText: "Epic ID (optional)" }
            RowLayout { Layout.fillWidth: true; Text { text: "Provider"; color: root.muted; Layout.preferredWidth: 100 } ComboBox { id: editProvider; Layout.fillWidth: true; model: root.providerChoiceLabels(); enabled: !!root.detail.ticket && root.detail.ticket.state !== "In Progress" } }
            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 250; TextArea { id: editDescription; color: root.ink; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap; selectByMouse: true; readOnly: !!root.detail.ticket && root.detail.ticket.state === "In Progress" } }
        }
        onAccepted: {
            var data = {ticket: root.selectedTicket, revision: root.detail.ticket.revision, title: editTitle.text, epic_id: editEpicId.text.trim()};
            if (root.detail.ticket.state !== "In Progress") {
                data.description = editDescription.text;
                data.provider_id = root.providerChoiceId(editProvider.currentIndex);

            }
            root.request("edit_ticket", data);
        }
    }
    Dialog {
        id: answerDialog; anchors.centerIn: parent; width: 650; modal: true; title: "Answer the paused team member"
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: ColumnLayout { RenderedText { id: questionText; Layout.fillWidth: true; sourceText: ""; dark: root.dark } ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 180; TextArea { id: answerText; color: root.ink; selectByMouse: true; wrapMode: TextEdit.Wrap } } }
        onAccepted: root.request("answer", {id: root.pendingQuestion, answer: answerText.text})
    }
    Dialog {
        id: providerDialog
        objectName: "providerDialog"
        property var expectedProvider: null
        property var expectedDefault: null
        anchors.centerIn: parent
        width: Math.min(root.width - 100, 760)
        modal: true
        property bool editing: false
        title: editing ? "Edit provider" : "Add provider"
        function loadProvider(provider) {
            expectedProvider = root.copyValue(provider || null);
            expectedDefault = root.providerPool.default_provider_id;
            editing = !!provider;
            providerIdField.text = provider ? provider.id : "";
            providerNameField.text = provider ? provider.name : "";
            providerEndpointField.text = provider ? provider.profile.base_url : "http://127.0.0.1:1234/v1";
            providerModelField.text = provider && provider.profile.model ? provider.profile.model : "";
            providerKeyField.text = provider && provider.profile.api_key_env ? provider.profile.api_key_env : "";
            providerTimeoutField.text = provider && provider.profile.timeout_seconds !== null && provider.profile.timeout_seconds !== undefined ? String(provider.profile.timeout_seconds) : "";
            providerReasoning.checked = provider ? !!provider.profile.round_trip_reasoning : false;
            providerOptions.text = provider ? JSON.stringify(provider.profile.request_options || {}, null, 2) : "{}";
            providerMakeDefault.checked = provider ? provider.id === root.providerPool.default_provider_id : root.providerEntries().length === 0;
            open();
        }
        contentItem: ColumnLayout {
            spacing: 11
            GridLayout {
                columns: 2
                Layout.fillWidth: true
                rowSpacing: 10
                columnSpacing: 16
                Text { text: "Provider ID"; color: root.muted; Layout.preferredWidth: 170 }
                Input { id: providerIdField; objectName: "providerIdField"; dark: root.dark; Layout.fillWidth: true; readOnly: providerDialog.editing; placeholderText: "e.g. local-qwen" }
                Text { text: "Friendly name"; color: root.muted }
                Input { id: providerNameField; objectName: "providerNameField"; dark: root.dark; Layout.fillWidth: true; placeholderText: "e.g. Desktop LM Studio — Qwen" }
                Text { text: "Base URL"; color: root.muted }
                Input { id: providerEndpointField; dark: root.dark; Layout.fillWidth: true; placeholderText: "http://127.0.0.1:1234/v1" }
                Text { text: "Model ID"; color: root.muted }
                RowLayout {
                    Layout.fillWidth: true
                    Input { id: providerModelField; dark: root.dark; Layout.fillWidth: true; placeholderText: "Blank = use the single model listed by the server" }
                    ActionButton {
                        text: "List models"; dark: root.dark
                        onClicked: {
                            try {
                                root.request("provider_models", {profile: {
                                    base_url: providerEndpointField.text.trim(),
                                    model: providerModelField.text.trim() || null,
                                    api_key_env: providerKeyField.text.trim() || null,
                                    timeout_seconds: providerTimeoutField.text.trim().length ? Number(providerTimeoutField.text) : null,
                                    request_options: JSON.parse(providerOptions.text || "{}"),
                                    round_trip_reasoning: providerReasoning.checked
                                }});
                            } catch (error) { root.statusMessage = "Invalid request options JSON: " + error; }
                        }
                    }
                }
                Text { text: "API key environment variable"; color: root.muted; wrapMode: Text.WordWrap }
                Input { id: providerKeyField; dark: root.dark; Layout.fillWidth: true; placeholderText: "Optional variable name, not the key value" }
                Text { objectName: "providerTimeoutLabel"; text: "Connection/setup timeout (seconds)"; color: root.muted; Layout.preferredWidth: 170; wrapMode: Text.WordWrap }
                Input { id: providerTimeoutField; objectName: "providerTimeoutField"; dark: root.dark; Layout.fillWidth: true; inputMethodHints: Qt.ImhFormattedNumbersOnly; placeholderText: "Blank = no setup timeout" }
            }
            Text { objectName: "providerTimeoutHelp"; text: "Applies to connections, request uploads, connection-pool waits, and metadata reads. Model generation and streaming have no read timeout."; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            StateCheckBox { id: providerReasoning; objectName: "providerReasoning"; modified: checked !== !!(providerDialog.expectedProvider && providerDialog.expectedProvider.profile.round_trip_reasoning); label: "Round-trip provider reasoning content" }
            Text { text: "Request options (JSON)"; color: root.muted }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 100
                TextArea { id: providerOptions; width: parent.width; color: root.ink; font.family: "monospace"; selectByMouse: true; wrapMode: TextEdit.NoWrap }
            }
            StateCheckBox {
                id: providerMakeDefault
                objectName: "providerMakeDefault"
                modified: checked !== (providerDialog.editing ? providerIdField.text === providerDialog.expectedDefault : root.providerEntries().length === 0)
                label: "Make this the default provider"
                enabled: !(providerDialog.editing && providerIdField.text === providerDialog.expectedDefault)
                ToolTip.visible: hovered && !enabled
                ToolTip.text: "A non-empty Provider Pool always has one default. Choose another provider as default from the pool before changing this one."
            }
            RowLayout {
                Layout.fillWidth: true
                ActionButton { text: "Cancel"; dark: root.dark; onClicked: providerDialog.close() }
                Item { Layout.fillWidth: true }
                ActionButton {
                    objectName: "providerSave"
                    text: "Save provider"; primary: true; dark: root.dark
                    enabled: providerIdField.text.trim().length > 0 && providerNameField.text.trim().length > 0 && providerEndpointField.text.trim().length > 0
                    onClicked: {
                        try {
                            root.request("save_provider", {provider: {
                                id: providerIdField.text.trim(),
                                name: providerNameField.text.trim(),
                                profile: {
                                    base_url: providerEndpointField.text.trim(),
                                    model: providerModelField.text.trim() || null,
                                    api_key_env: providerKeyField.text.trim() || null,
                                    timeout_seconds: providerTimeoutField.text.trim().length ? Number(providerTimeoutField.text) : null,
                                    request_options: JSON.parse(providerOptions.text || "{}"),
                                    round_trip_reasoning: providerReasoning.checked
                                }
                            }, make_default: providerMakeDefault.checked, expected: root.copyValue(providerDialog.expectedProvider),
                               expected_default: providerDialog.expectedDefault});
                        } catch (error) { root.statusMessage = "Invalid request options JSON: " + error; }
                    }
                }
            }
        }
    }

    Dialog {
        id: pmMessageDeleteDialog
        anchors.centerIn: parent; width: 480; modal: true
        title: "Delete Project Manager message?"
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Text {
            text: "Delete this message from the Project Manager conversation? Any tool results attached to it will also be removed from the conversation."
            color: root.ink; wrapMode: Text.WordWrap
        }
        onAccepted: {
            if (root.pmPendingMessageDeletionId)
                root.request("pm_delete_message", {id: root.pmPendingMessageDeletionId});
            root.pmPendingMessageDeletionId = "";
        }
        onRejected: root.pmPendingMessageDeletionId = ""
    }
    Dialog {
        id: pmClearConversationDialog
        anchors.centerIn: parent; width: 520; modal: true
        title: "Clear Project Manager conversation?"
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Text {
            text: "Permanently clear the Project Manager chat history? This also clears the model's conversation context. Saved goals, plans, settings, tickets and execution records are not changed."
            color: root.ink; wrapMode: Text.WordWrap
        }
        onAccepted: root.request("pm_clear_conversation")
    }
    Dialog {
        id: pmProfileDeleteDialog
        objectName: "pmProfileDeleteDialog"
        property var expectedProfile: null
        property string profileId: ""
        function loadProfile() {
            expectedProfile = root.copyValue(root.pmExpectedProfile);
            profileId = root.pmEditingProfileId;
            open();
        }
        anchors.centerIn: parent; width: 530; modal: true
        title: "Delete global Project Manager profile?"
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Text {
            text: "Permanently delete '" + (pmProfileDeleteDialog.expectedProfile ? pmProfileDeleteDialog.expectedProfile.name : "") +
                  "' from the global library? Other projects using it will use the default role when opened."
            color: root.ink; wrapMode: Text.WordWrap
        }
        onAccepted: if (profileId) root.request("pm_profile_delete", {id: profileId, expected: root.copyValue(expectedProfile)})
    }
    Dialog {
        id: settingsReloadDialog
        objectName: "settingsReloadDialog"
        anchors.centerIn: parent
        width: Math.min(root.width - 120, 520)
        modal: true
        title: "Reload settings?"
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Text {
            text: "Discard unsaved changes on Settings and Tools and load the latest saved values?"
            color: root.ink
            wrapMode: Text.WordWrap
        }
        onAccepted: root.settingsReloadRequestId = root.request("snapshot")
    }
    Dialog {
        id: advancedDialog; objectName: "advancedSettingsDialog"; anchors.centerIn: parent; width: Math.min(root.width - 100, 940); height: root.height - 140; modal: true; title: "Advanced settings — validated JSON"
        property string draftScope: "project"
        property var expectedSnapshots: ({})
        function loadDraft() {
            draftScope = settingsScope.currentIndex === 0 ? "project" : "global";
            expectedSnapshots = root.copyValue(root.settingsEditorSnapshots);
            advancedText.text = JSON.stringify(root.settingsEditorValues, null, 2);
            open();
        }
        contentItem: ColumnLayout {
            Text { text: "Edit allow/ask/deny tool_rules, MCP servers, setup commands, budgets and cleanup. Provider/model configurations are managed in the Provider Pool."; wrapMode: Text.WordWrap; Layout.fillWidth: true; color: root.muted; font.pixelSize: 12 }
            ScrollView { Layout.fillWidth: true; Layout.fillHeight: true; clip: true; TextArea { id: advancedText; objectName: "advancedSettingsText"; color: root.ink; font.family: "monospace"; font.pixelSize: 13; selectByMouse: true; wrapMode: TextEdit.NoWrap } }
            RowLayout { ActionButton { text: "Cancel"; dark: root.dark; onClicked: advancedDialog.close() } Item { Layout.fillWidth: true } ActionButton { objectName: "advancedSettingsSave"; text: "Validate & save"; primary: true; dark: root.dark; onClicked: { try { root.saveSettingsDraft(JSON.parse(advancedText.text), advancedDialog.draftScope, advancedDialog.expectedSnapshots); } catch (error) { root.statusMessage = "Invalid JSON: " + error; } } } }
        }
    }
    Dialog { id: modelsDialog; anchors.centerIn: parent; width: 580; height: 360; modal: true; title: "Models listed by the provider endpoint"; standardButtons: Dialog.Close; contentItem: ListView { model: root.models; clip: true; delegate: ItemDelegate { required property string modelData; width: ListView.view.width; text: modelData; onClicked: { providerModelField.text = modelData; modelsDialog.close(); root.statusMessage = "Model selected in the provider form. Save the provider to apply."; } } } }
    Dialog { id: mergeDialog; anchors.centerIn: parent; width: 580; modal: true; title: "Apply this integration candidate?"; standardButtons: Dialog.Yes | Dialog.No; contentItem: Text { text: "Merge the inspected candidate into " + (root.pendingMerge.target_branch || "") + "?\n\nGit merges against the current target branch. Worktree/checkpoint cleanup follows the configured policy."; color: root.ink; wrapMode: Text.WordWrap }
        onAccepted: root.request("merge", {id: root.pendingMerge.id, candidate: root.pendingMerge.candidate_oid, target: root.pendingMerge.target_oid}) }
    Dialog { id: cancelDialog; anchors.centerIn: parent; width: 560; modal: true; title: "Cancel this ticket run?"; standardButtons: Dialog.Yes | Dialog.No; contentItem: Text { text: "Stop this run and its owned processes? Source, checkpoints and history remain. Interrupted external effects may need reconciliation before work resumes."; color: root.ink; wrapMode: Text.WordWrap }
        onAccepted: root.request("cancel", {ticket: root.selectedTicket}) }
    Dialog {
        id: deleteAttemptDialog
        objectName: "deleteAttemptDialog"
        anchors.centerIn: parent
        width: Math.min(620, root.width - 80)
        modal: true
        title: "Delete attempt and rewind ticket?"
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Text {
            text: "Delete " + (root.pendingDeleteAttempt.step || "selected step") +
                  " · attempt " + (root.pendingDeleteAttempt.number || "") +
                  " and every subsequent attempt? Their conversations, outputs, diffs, checkpoints and associated work will be discarded. " +
                  "AgileCode will pause the ticket, restore the worktree files to the state before the selected attempt, " +
                  "and leave that step ready to run again. External effects outside the worktree cannot be undone. " +
                  "Earlier attempts remain intact. This cannot be undone."
            color: root.ink
            wrapMode: Text.WordWrap
        }
        onAccepted: {
            if (root.pendingDeleteAttempt.id && root.selectedTicket)
                root.request("delete_attempt", {ticket: root.selectedTicket, attempt: root.pendingDeleteAttempt.id});
        }
    }
    Dialog {
        id: deleteTicketDialog
        objectName: "deleteTicketDialog"
        anchors.centerIn: parent
        width: 620
        modal: true
        title: root.detail.ticket ? "Permanently delete " + root.detail.ticket.key + "?" : "Permanently delete ticket?"
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Text {
            text: "This is destructive and cannot be undone. AgileCode will stop the ticket, discard its uncommitted work, and permanently remove its worktrees, branch, checkpoints, integration state, artifacts, conversations, execution history, and ticket record. Other tickets are not modified."
            color: root.ink
            wrapMode: Text.WordWrap
        }
        onAccepted: root.request("delete_ticket", {ticket: root.selectedTicket})
    }
    Dialog {
        id: restoreDialog; anchors.centerIn: parent; width: 700; height: Math.min(650, root.height - 100); modal: true; title: "Inspect checkpoint restoration"
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: ScrollView { TextArea { id: restoreText; color: root.ink; font.family: "monospace"; font.pixelSize: 12; readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap } }
        onAccepted: root.request("restore_checkpoint", {ticket: root.selectedTicket, id: root.pendingRestore.checkpoint_id, expected_tree: root.pendingRestore.expected_tree})
    }
    Dialog {
        id: pathDialog; property string operation: "backup"; anchors.centerIn: parent; width: 680; modal: true; title: operation === "backup" ? "Create portable project backup" : "Export ticket history"
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: ColumnLayout { Text { text: "Choose a new output path. Existing files are never overwritten. Backups require an idle engine and a clean original checkout."; color: root.muted; wrapMode: Text.WordWrap; Layout.fillWidth: true } Input { id: pathField; dark: root.dark; Layout.fillWidth: true } }
        onAccepted: root.request(operation, {ticket: root.selectedTicket, path: pathField.text})
    }
    Dialog { id: errorDialog; anchors.centerIn: parent; width: Math.min(680, root.width - 80); modal: true; title: "Action needs attention"; standardButtons: Dialog.Ok; contentItem: Text { id: errorText; color: root.ink; wrapMode: Text.WrapAnywhere; font.pixelSize: 14 } }
    Dialog { id: quitDialog; anchors.centerIn: parent; width: 600; modal: true; title: "Close AgileCode?"; standardButtons: Dialog.Yes | Dialog.No; contentItem: Text { text: "Closing this host stops model requests and owned shells. Completed steps and conversations are retained. Shell environment state will not survive. Interrupted commands are recorded in ticket conversations and may have partial effects."; color: root.ink; wrapMode: Text.WordWrap }
        onAccepted: { root.closingConfirmed = true; root.close(); } }
}
