"""Say WHO is asking: what a host does and a vertical cannot.

The agenda refuses a call that does not carry the caller's role, and only the host knows who is
writing. ``AsCaller`` wraps the dispatcher of ONE conversation: the model neither sees nor fills the
three fields, and whatever it writes in them is dropped. The two other examples use it:

    disp = AsCaller(await MCPDispatcher.create(session), identity_id="ana", role="GUEST")

The library obeys the ``role`` it is given. Take ``role`` and ``identity_id`` from your OWN session, and
strip any that arrive inside a model's tool-call arguments: a model that writes ``role="ADMIN"`` would
be answered as one. Four tools take no role at all, so the host gates them itself: here a visitor is
not offered ``block_schedule``, ``set_schedule_settings`` and ``set_auto_confirm``, and
``book_appointment`` records the visitor's own id, never one the model wrote.
"""

import copy


class AsCaller:
    """The agenda's dispatcher, for one caller. Whoever is not staff is a visitor."""

    HOST_OWNED = ("identity_id", "role", "guest_id")
    STAFF = ("employee", "secretary", "supervisor", "admin")
    STAFF_ONLY = ("block_schedule", "set_schedule_settings", "set_auto_confirm")

    def __init__(self, inner, *, identity_id, role):
        from cogno_anima.tools import bind_delegated

        self._inner, self._id, self._role = inner, identity_id, role
        self._visitor = str(role).lower() not in self.STAFF
        # Bound, not forwarded by ``__getattr__``: from Python 3.12 on a protocol probe does not see a
        # forwarded method, and the confirmation of a cancellation would switch off in silence.
        bind_delegated(self, inner, "is_mutating", "requires_confirmation")

    def tools_schema(self):
        out = [copy.deepcopy(tool) for tool in self._inner.tools_schema()
               if not self._refuses(tool["function"]["name"])]
        for tool in out:
            for field in self.HOST_OWNED:
                tool["function"]["parameters"].get("properties", {}).pop(field, None)
        return out

    def _refuses(self, name):
        return self._visitor and name in self.STAFF_ONLY

    async def execute(self, name, arguments):
        if self._refuses(name):                  # hidden from the model, which may still write the name
            from cogno_anima import ToolResult

            return ToolResult(output="", ok=False, error=f"unknown tool: {name}")
        said = {"identity_id": self._id, "role": self._role}
        # A visitor books for themselves. Staff book for a client, whose id is not theirs: the booking
        # carries the client's name and no id, unless your host knows it and adds it here. In a listing
        # ``guest_id`` is a filter, not who is asking.
        if self._visitor and name != "list_appointments":
            said["guest_id"] = self._id
        takes = next((tool["function"]["parameters"].get("properties", {})
                      for tool in self._inner.tools_schema() if tool["function"]["name"] == name), {})
        args = {k: v for k, v in arguments.items() if k not in self.HOST_OWNED}
        return await self._inner.execute(name, {**args, **{k: v for k, v in said.items() if k in takes}})
