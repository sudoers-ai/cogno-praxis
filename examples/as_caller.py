"""Say WHO is asking: what a host does and a vertical cannot.

The agenda refuses a call that does not carry the caller's role, and only the host knows who is
writing. ``AsCaller`` wraps the dispatcher of ONE conversation: the model neither sees nor fills the
three fields, and whatever it writes in them is dropped. The two other examples use it:

    disp = AsCaller(await MCPDispatcher.create(session), identity_id="ana", role="GUEST")
"""

import copy


class AsCaller:
    """The agenda's dispatcher, for a caller who books for themselves."""

    HOST_OWNED = ("identity_id", "role", "guest_id")

    def __init__(self, inner, *, identity_id, role):
        from cogno_anima.tools import bind_delegated

        self._inner, self._id, self._role = inner, identity_id, role
        # Bound, not forwarded by ``__getattr__``: from Python 3.12 on a protocol probe does not see a
        # forwarded method, and the confirmation of a cancellation would switch off in silence.
        bind_delegated(self, inner, "is_mutating", "requires_confirmation")

    def tools_schema(self):
        out = copy.deepcopy(self._inner.tools_schema())
        for tool in out:
            for field in self.HOST_OWNED:
                tool["function"]["parameters"].get("properties", {}).pop(field, None)
        return out

    async def execute(self, name, arguments):
        said = {"identity_id": self._id, "role": self._role, "guest_id": self._id}
        if name == "list_appointments":          # there ``guest_id`` is a filter, not who is asking
            del said["guest_id"]
        takes = next((tool["function"]["parameters"].get("properties", {})
                      for tool in self._inner.tools_schema() if tool["function"]["name"] == name), {})
        args = {k: v for k, v in arguments.items() if k not in self.HOST_OWNED}
        return await self._inner.execute(name, {**args, **{k: v for k, v in said.items() if k in takes}})
