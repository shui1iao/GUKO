"""Bot-local callback references. Raw action strings never travel as TG callbacks."""
from collections import OrderedDict
from contextvars import ContextVar
import secrets
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import ExtBot
from telegram.request import HTTPXRequest
from auth import resolve_ssh


TOOLS = {alias: name for name, aliases in {
    'tcpq': 'tqask tqmode tqrun', 'ipq': 'ipq ipqproto ipqrun',
    'nq': 'nqask nqsel nqtoggle nqproto nqrun', 'gb5': 'gb5',
    'ippure': 'ippure ippureip', 'bgp': 'bgp bgpip',
    'nexttrace': 'ntask ntrun', 'stream': 'stream streamrun',
}.items() for alias in aliases.split()}


def tool_for(data, confirmations):
    parts = data.split(':')
    if parts[0] in ('proxy', 'proxyrun') and len(parts) > 1:
        return parts[1]
    if parts[0] == 'katinstall' and len(parts) == 2:
        return confirmations.get(parts[1], {}).get('kind')
    return TOOLS.get(parts[0])


def target_id(data):
    parts = data.split(':')
    action = parts[0]
    if action in ('proxy', 'proxyrun') or (action == 'sort' and len(parts) == 3 and parts[1] in ('up', 'down')):
        return parts[-1]
    if action in ('bgpip', 'ippureip'):
        return None
    if action in TOOLS or action.startswith('hist') or action in ('srv', 'jobsrv', 'testssh', 'edit', 'editfield', 'editdefault', 'delask', 'delconfirm'):
        return parts[1] if len(parts) > 1 else ''
    # katinstall has its own one-use ticket including user and endpoint.
    return None


def endpoint_map(inv, server_id):
    result = {}
    for s in inv.get('servers', []):
        sid = server_id(s)
        if not sid or sid in result:
            result[sid] = None
            continue
        try:
            cfg = resolve_ssh(s, inv)
            result[sid] = (sid, s.get('name'), s.get('host'), cfg['host'], cfg['port'], cfg['user'], s.get('endpoint_generation', 0))
        except (ValueError, TypeError, KeyError):
            result[sid] = None
    return result


class ButtonStore:
    def __init__(self, endpoints, *, ttl=86400, limit=8192):
        self.endpoints = endpoints
        self.ttl, self.limit = ttl, limit
        self.entries = OrderedDict()
        self.by_action = {}

    def issue(self, chat, action, binding):
        key = (str(chat), action, binding)
        now = time.monotonic()
        token = self.by_action.get(key)
        if token and self.entries[token][0] > now:
            return token
        if token:
            del self.entries[token]
        while len(self.entries) >= self.limit:
            _, (_, old) = self.entries.popitem(last=False)
            self.by_action.pop(old, None)
        token = 'g:' + secrets.token_urlsafe(18)
        self.entries[token] = (now + self.ttl, key)
        self.by_action[key] = token
        return token

    def keyboard(self, chat, markup):
        rows = []
        endpoints = None
        for row in markup.inline_keyboard:
            buttons = []
            for btn in row:
                action = btn.callback_data
                if not action:
                    buttons.append(btn)
                    continue
                sid = target_id(action)
                if sid is not None and endpoints is None:
                    endpoints = self.endpoints()
                binding = endpoints.get(sid) if sid is not None else None
                token = self.issue(chat, action, binding)
                buttons.append(InlineKeyboardButton(btn.text, callback_data=token))
            rows.append(buttons)
        return InlineKeyboardMarkup(rows)

    def resolve(self, chat, token):
        item = self.entries.get(token)
        if not item or time.monotonic() >= item[0]:
            return None
        owner, action, binding = item[1]
        if owner != str(chat):
            return None
        sid = target_id(action)
        if sid is not None and (not binding or self.endpoints().get(sid) != binding):
            return None
        if action.startswith('delconfirm:'):
            self.entries.pop(token, None)
            self.by_action.pop(item[1], None)
        return action


# A mutable flag is shared by the handler and its acknowledgement timer only.
ack = ContextVar('guko_callback_ack', default=None)


class PanelBot(ExtBot):
    __slots__ = ('_buttons',)

    def __init__(self, token, buttons, **kwargs):
        # ApplicationBuilder's own default. A bare Bot gets a pool of one, so
        # concurrent reports would fail with pool timeouts.
        super().__init__(token, request=HTTPXRequest(connection_pool_size=256), **kwargs)
        self._buttons = buttons

    async def _do_post(self, endpoint, data, **kwargs):
        # PTB 21.9 passes TelegramObjects here before RequestParameter serialization.
        if endpoint == 'answerCallbackQuery':
            state = ack.get()
            if state and state['id'] == data.get('callback_query_id'):
                if state['answered']:
                    return True
                state['answered'] = True
        markup = data.get('reply_markup')
        if isinstance(markup, InlineKeyboardMarkup):
            data = dict(data, reply_markup=self._buttons.keyboard(data['chat_id'], markup))
        try:
            return await super()._do_post(endpoint, data, **kwargs)
        except BadRequest as exc:
            if endpoint in ('editMessageText', 'editMessageReplyMarkup') and str(exc).lower().startswith('message is not modified'):
                return True
            raise
