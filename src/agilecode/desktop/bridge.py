"""Qt adapter only: background asyncio host, JSON commands, and queued read models."""
from __future__ import annotations
import asyncio
import concurrent.futures
import json
import logging
from logging.handlers import RotatingFileHandler
import queue
import threading
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4
from PySide6.QtCore import QObject, Signal, Slot, QTimer
from agilecode.core.application import Application
from agilecode.core.types import (Settings, Team, AgileCodeError, NATIVE_TOOL_NAMES,
                                  ModelProfile, ProviderConfig)


def desktop_log(global_root):
    directory = Path(global_root).expanduser() if global_root else Path.home() / ".agilecode"
    log = logging.Logger(__name__)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(directory / "desktop.log", maxBytes=2_000_000,
                                      backupCount=1, encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    return log


class EngineThread(threading.Thread):
    def __init__(self,project,global_root,initialize,outbox):
        super().__init__(name="AgileCode-engine",daemon=True)
        self.project,self.global_root,self.initialize,self.outbox=project,global_root,initialize,outbox
        self.ready=threading.Event();self.stop_requested=threading.Event();self.loop=None;self.app=None
    def run(self):
        self.loop=asyncio.new_event_loop();asyncio.set_event_loop(self.loop)
        async def start():
            self.app=Application(self.project,self.global_root)
            self.app.events.subscribe(lambda event:self.outbox.put(("event",asdict(event))))
            notice=await self.app.open(initialize=self.initialize)
            self.outbox.put(("ready",notice))
        try:
            self.loop.run_until_complete(start());self.ready.set()
            if not self.stop_requested.is_set():
                self.loop.run_forever()
        except BaseException as exc:
            self.outbox.put(("fatal",str(exc)));self.ready.set()
        finally:
            if self.app:
                try:self.loop.run_until_complete(self.app.close())
                except Exception:pass
            for task in asyncio.all_tasks(self.loop):task.cancel()
            self.loop.run_until_complete(asyncio.gather(*asyncio.all_tasks(self.loop),return_exceptions=True))
            self.loop.close()
    def stop(self):
        self.stop_requested.set()
        # Startup observes stop_requested before run_forever. Do not interrupt
        # open() or tear down its loop while it owns physical work.
        if self.loop and self.loop.is_running() and self.ready.is_set() and self.app is not None:
            future = asyncio.run_coroutine_threadsafe(self.app.close(), self.loop)
            future.result()
            if self.loop.is_running():
                self.loop.call_soon_threadsafe(self.loop.stop)
        if self.ident is not None:
            self.join()


class Bridge(QObject):
    response = Signal(str,str,str)  # request id, action, JSON envelope
    event = Signal(str)            # JSON immutable event
    ready = Signal(str)
    fatal = Signal(str)
    def __init__(self,project,global_root=None,initialize=False):
        super().__init__()
        self.outbox=queue.Queue()
        self.worker=EngineThread(project,global_root,initialize,self.outbox)
        self.log = desktop_log(global_root)
        self.windows=[];self.dark=True
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self._poll);self.timer.start()
        self.worker.start()

    @Slot(str,str,result=str)
    def dispatch(self,action,payload="{}"):
        identity=uuid4().hex
        try:
            data=json.loads(payload or "{}")
            if action in {"move", "start", "resume", "resume_execution", "create", "pm_message", "discuss", "feedback", "ticket_note", "epic_create", "epic_delete"}:
                data.setdefault("request_id", identity)
            if (action in {"start","resume","resume_execution","resume_all","restore_checkpoint","delete_attempt","merge","cleanup","prepare_merge"} or (action == "move" and data.get("state") == "In Progress")) and any(hasattr(w,"dirty") and w.dirty() for w in self.windows):
                raise AgileCodeError("Save or discard open source buffers before changing the execution/integration state.")
            if not self.worker.ready.is_set() or not self.worker.loop or not self.worker.loop.is_running():
                raise AgileCodeError("Project engine is not ready.")
            future=asyncio.run_coroutine_threadsafe(self._execute(action,data),self.worker.loop)
            def finished(f):
                try:result={"ok":True,"data":f.result()}
                except BaseException as exc:
                    result={"ok":False,"error":str(exc) or type(exc).__name__}
                    if getattr(exc, "conversation_input", None):
                        result["input"] = exc.conversation_input
                    elif getattr(exc, "conversation_input_unknown", False):
                        result["input_status"] = "unknown"
                self.outbox.put(("response",(identity,action,result)))
            future.add_done_callback(finished)
        except Exception as exc:self.outbox.put(("response",(identity,action,{"ok":False,"error":str(exc)})))
        return identity

    async def _execute(self,action,d):
        try:
            return await Bridge._execute_command(self,action,d)
        except BaseException as exc:
            # A failed command can still have durably accepted its input before
            # old-turn cleanup or model work failed. Recover through the same
            # application query for every role, even when an event was missed.
            if action in {"pm_message", "discuss", "feedback"} and d.get("request_id"):
                try:
                    receipt = await self.worker.app.conversation_input_receipt(d["request_id"])
                except BaseException:
                    receipt = None  # Keep the original error; retries retain their input ID.
                    exc.conversation_input_unknown = True
                if receipt is not None:
                    exc.conversation_input = receipt
            raise

    async def _execute_command(self,action,d):
        app=self.worker.app
        if action=="snapshot":
            settings_snapshot = await app.config.snapshots()
            return {"project":str(app.root),"board":await app.board(d.get("query",""),include_archived=d.get("archived",False)),
                    "settings":settings_snapshot["effective"],
                    "settings_snapshots":{"project":settings_snapshot["project"],"global":settings_snapshot["global"]},
                    "providers":app.config.providers_snapshot(),
                    "teams":await app.catalog.list_teams(),
                    "skills":await asyncio.to_thread(app.catalog.list_skills,["*"]),
                    "discussions":await app.discussion.list(),
                    "project_manager":await app.project_manager.snapshot(),
                    "native_tools":[{"name":name,"label":name} for name in NATIVE_TOOL_NAMES],
                    **(await app.conversation_activity())}
        if action=="generation_rate":return app.generation_rate()
        if action=="tool_catalog":
            return await app.tool_catalog()
        if action=="board":return await app.board(d.get("query",""),include_archived=d.get("archived",False))
        if action=="detail":return await app.ticket_detail(d["ticket"])
        if action=="epic_list":return await app.list_epics()
        if action=="epic_create":
            return await app.create_epic(d["epic_id"],d["title"],d.get("description",""),d.get("completion_criteria",""),request_id=d.get("request_id"))
        if action=="epic_delete":
            return await app.delete_epic(d["epic_id"],expected_revision=d.get("revision"),request_id=d.get("request_id"))
        if action=="epic_detail":return await app.get_epic(d["epic_id"])
        if action=="epic_edit":
            fields={key:d[key] for key in ("title","description","completion_criteria","status") if key in d}
            return await app.update_epic(d["epic_id"],expected_revision=d.get("revision"),**fields)
        if action=="step_diff":return await app.step_diff(d["ticket"],d["attempt"])
        if action=="create":
            ticket=await app.create_ticket(d["title"],d.get("description",""),team_ref=d.get("team_ref"),process_id=d.get("process_id"),provider_id=d.get("provider_id"),epic_id=d.get("epic_id"),merge_auto=d.get("merge_auto"),source_discussion_id=d.get("source_discussion_id"),request_id=d.get("request_id"))
            if d.get("ready"):ticket=await app.move_ticket(ticket["id"],"Ready",request_id=(d["request_id"]+":ready") if d.get("request_id") else None)
            return ticket
        if action=="edit_ticket":return await app.edit_ticket(d.pop("ticket"),expected_revision=d.pop("revision"),**d)
        if action=="ticket_note":
            return await app.add_ticket_note(
                d["ticket"], d["text"], author="user", request_id=d.get("request_id"),
            )
        if action=="move":return await app.move_ticket(d["ticket"],d["state"],expected_revision=d.get("revision"),position=d.get("position"),request_id=d.get("request_id"))
        if action=="start":return await app.start_ticket(d["ticket"],allow_dirty_base=d.get("allow_dirty_base",False),request_id=d.get("request_id"))
        if action in {"resume","resume_execution"}:await app.resume_run(d["ticket"],request_id=d.get("request_id"));return {"resumed":True}
        if action=="pause":await app.pause_run(d["ticket"]);return {"pause_requested":True}
        if action=="pause_all":return await app.pause_all()
        if action=="resume_all":return await app.resume_all()
        if action=="stop_generation":return await app.stop_generation(d["ticket"])
        if action=="cancel":await app.cancel_run(d["ticket"]);return {"cancelled":True}
        if action=="delete_ticket":return await app.delete_ticket(d["ticket"])
        if action=="delete_attempt":return await app.delete_attempt(d["ticket"],d["attempt"])
        if action=="archive":await app.archive_ticket(d["ticket"],d.get("archived",True));return {}
        if action=="dependency":await app.add_dependency(d["ticket"],(await app.find_ticket(d["depends_on"]))["id"]);return {}
        if action=="remove_dependency":await app.remove_dependency(d["ticket"],d["depends_on"]);return {}
        if action=="feedback":return await app.submit_feedback(d["ticket"],d["text"],interrupt=d.get("interrupt",False),input_id=d.get("request_id"))
        if action=="answer":await app.answer(d["id"],d["answer"]);return {}
        if action=="conversation":
            return await app.conversation_page(d["session"],before=d.get("before"),after=d.get("after"))
        if action=="request":
            return {"title":"Exact requests and prompts", "text":json.dumps(await app.exact_requests(d["session"]),indent=2),"language":"json"}
        if action=="settings":
            await app.config.save(Settings.model_validate(d["settings"]),d.get("scope","project"),default_fields=d.get("default_fields"),**({"expected":d["expected"]} if "expected" in d else {}));return app.config.settings.model_dump(mode="json")
        if action=="reset_settings":
            return await app.config.reset_project(**({"expected":d["expected"]} if "expected" in d else {}))
        if action=="save_team":return {"ref":await app.catalog.save_team(Team.model_validate(d["team"]),d["scope"],**({"expected":d["expected"]} if "expected" in d else {}))}
        if action=="providers":return app.config.providers_snapshot()
        if action=="save_provider":
            return app.config.save_provider(
                ProviderConfig.model_validate(d["provider"]),
                make_default=d.get("make_default",False),
                **{key:d[key] for key in ("expected","expected_default") if key in d},
            )
        if action=="default_provider":return app.config.set_default_provider(d["provider_id"],**{key:d[key] for key in ("expected","expected_default") if key in d})
        if action=="delete_provider":return app.config.delete_provider(d["provider_id"],**{key:d[key] for key in ("expected","expected_default") if key in d})
        if action=="provider_models":
            profile = (
                ModelProfile.model_validate(d["profile"])
                if d.get("profile") is not None
                else app.config.get_provider(d.get("provider_id")).profile
            )
            return await app.models(profile=profile)
        if action=="models":return await app.models(d.get("provider_id"))
        if action=="prepare_merge":return await app.prepare_integration(d["ticket"],wait=False,rebuild=d.get("rebuild",False))
        if action=="merge":return await app.approve_integration(d["id"],d["candidate"],d["target"])
        if action=="cleanup":return await app.retry_cleanup(d["ticket"])
        if action=="checkpoint":return await app.checkpoint(d["ticket"],d.get("label","User checkpoint"))
        if action=="preview_checkpoint":
            return await app.preview_checkpoint(d["ticket"],d["id"])
        if action=="restore_checkpoint":return await app.restore_checkpoint(d["ticket"],d["id"],d["expected_tree"])
        if action=="job":return await app.job_output(d["id"],d.get("offset",0))
        if action=="stop_job":return await app.stop_job(d["id"])
        if action=="stdin":return await app.send_stdin(d["id"],d["text"])
        if action=="backup":return await app.backup(d["path"])
        if action=="export":return await app.export_ticket(d["ticket"],d["path"])
        if action=="discussion_list":return await app.discussion.list(include_archived=d.get("archived",False))
        if action=="discussion_create":return await app.discussion.create(d.get("title"))
        if action=="discussion_rename":return await app.discussion.rename(d["discussion"],d["title"])
        if action=="discussion_archive":return await app.discussion.archive(d["discussion"],d.get("archived",True))
        if action=="discussion_stop":return await app.discussion.stop(d["discussion"])
        if action=="discussion_ticket_draft":return await app.discussion.draft_ticket(d["discussion"])
        if action=="discuss":return await app.discussion.ask(d["discussion"],d["text"],input_id=d.get("request_id"))
        if action=="discussion_history":return await app.discussion.history(d["discussion"])
        if action=="pm_snapshot":return await app.project_manager.snapshot()
        if action=="pm_checkpoint_presentation":return await app.project_manager.checkpoint_presentation()
        if action=="pm_checkpoint_decision":return await app.project_manager.checkpoint_decision(d["decision"])
        if action=="pm_resume":return await app.project_manager.resume()
        if action=="pm_pause":return await app.project_manager.pause()
        if action=="pm_off":return await app.project_manager.turn_off()
        if action=="pm_stop":return await app.project_manager.stop_response()
        if action=="pm_message":return await app.project_manager.message(d["text"],input_id=d.get("request_id"))
        if action=="pm_delete_message":return await app.project_manager.delete_message(d["id"])
        if action=="pm_clear_conversation":return await app.project_manager.clear_conversation()
        if action=="pm_settings":return await app.project_manager.save_settings(d["settings"])
        if action=="pm_save_defaults":return await app.project_manager.save_global_defaults(d["settings"])
        if action=="pm_use_defaults":return await app.project_manager.use_global_defaults()
        if action=="pm_profile_save":return app.project_manager.save_profile(d["profile"],**({"expected":d["expected"]} if "expected" in d else {}))
        if action=="pm_profile_delete":return await app.project_manager.delete_profile(d["id"],**({"expected":d["expected"]} if "expected" in d else {}))
        if action=="pm_profiles":return app.project_manager.list_profiles()
        if action=="code":return await app.source_view(d["ticket"],d["path"])
        if action=="save_code":return {**(await app.save_source(d["ticket"],d["path"],d["content"],d["hash"])),"view_id":d.get("view_id")}
        if action=="diff":return {"title":"Complete ticket diff","text":await app.diff(d["ticket"]),"language":"diff"}
        if action=="integration_diff":return {"title":"Integration candidate against exact target","text":await app.integration_diff(d["id"]),"language":"diff"}
        if action=="compare_file":return await app.compare_file(d["ticket"],d["path"])
        if action=="file_list":return await app.file_list(d["ticket"])
        raise AgileCodeError("Unknown UI command: "+action)

    @Slot()
    def _poll(self):
        # Coalesce only consecutive model deltas. Flush them before any lifecycle
        # event/response so Start -> deltas -> Finish ordering is never inverted.
        coalesced={}
        order=[]

        def flush_deltas():
            for key in order:
                self.event.emit(json.dumps(coalesced[key],ensure_ascii=False))
            coalesced.clear();order.clear()

        for _ in range(512):
            try:kind,value=self.outbox.get_nowait()
            except queue.Empty:break
            # All three conversations use the same delta batching contract.
            # Tool fragments and lifecycle events remain ordered and unmodified.
            if kind=="event":
                event_kind=value["kind"]
                if event_kind in {"ModelTextDelta","ModelReasoningDelta"}:
                    channel=event_kind
                elif event_kind in {"DiscussionDelta","ProjectManagerDelta"} and value["data"].get("kind") in {"text","reasoning"}:
                    channel=value["data"]["kind"]
                else:
                    channel=None
                if channel is not None:
                    key=(event_kind,value["session_id"],value["data"].get("request_id"),channel)
                    if key in coalesced:
                        coalesced[key]["data"]["value"]+=value["data"]["value"]
                    else:
                        coalesced[key]=value
                        order.append(key)
                    continue

            flush_deltas()
            if kind=="ready":self.ready.emit(json.dumps(value))
            elif kind=="fatal":
                self.log.critical("%s | engine stopped | %s", self.worker.project, value)
                self.fatal.emit(value)
            elif kind=="event":self.event.emit(json.dumps(value,ensure_ascii=False))
            elif kind=="response":
                identity,action,envelope=value
                if not envelope["ok"]:
                    self.log.error("%s | %s | %s", self.worker.project, action, envelope["error"])
                elif action in {"pause_all", "resume_all"}:
                    for error in envelope["data"].get("errors", []):
                        self.log.error("%s | %s | %s", self.worker.project, action, error)
                if envelope["ok"] and action in {"snapshot","settings","reset_settings"}:
                    settings = envelope["data"].get("settings",envelope["data"])
                    self.dark = settings.get("theme","dark") == "dark"
                if envelope["ok"] and action in {"code","compare_file","diff","integration_diff","request"}:
                    self._show_document(action,envelope["data"])
                if envelope["ok"] and action=="delete_ticket":
                    ticket_id=envelope["data"]["ticket"]
                    remaining=[]
                    for window in self.windows:
                        if getattr(window,"ticket_id",None)==ticket_id:
                            if hasattr(window,"pane"):
                                window.pane.document().setModified(False)
                            window.close()
                        else:
                            remaining.append(window)
                    self.windows=remaining
                if envelope["ok"] and action=="save_code":
                    for window in self.windows:
                        if hasattr(window,"saved") and getattr(window,"view_id",None)==envelope["data"].get("view_id"):window.saved(envelope["data"])
                self.response.emit(identity,action,json.dumps(envelope,ensure_ascii=False,default=str))
        flush_deltas()

    def _show_document(self,action,data):
        from .codeview import CodeWindow, DiffWindow
        dark=self.dark
        if action=="compare_file":window=DiffWindow(data,dark=dark)
        elif action=="code":
            window=CodeWindow(data["path"],data["content"],dark=dark,editable=data["editable"],file_hash=data["hash"])
            window.view_id=uuid4().hex
            window.ticket_id=data["ticket"]
            def save(text,hash_):self.dispatch("save_code",json.dumps({"ticket":data["ticket"],"path":data["path"],"content":text,"hash":hash_,"view_id":window.view_id}))
            window.save_requested.connect(save)
        else:
            text=data["text"]
            # The document viewer receives complete text. Incremental UI rendering is
            # managed by the view rather than permanently dropping content.
            window=CodeWindow(data["title"],text,dark=dark,language=data.get("language"))
        self.windows.append(window);window.show()

    def close(self):
        self.timer.stop()
        self.worker.stop()
        for handler in self.log.handlers:
            handler.close()
        for window in self.windows:window.close()
