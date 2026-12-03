import asyncio
import json
import time
from datetime import date

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import TelegramMethod
from aiogram.types import Message, Update

from app.config import DAYS
from app.db import get_binding, get_group, touch_user
from app.journal import NoSource
from app.loader import bot
from app.logs import log
from app.sync import load_exams, load_week
from app.timeutil import day_of, monday_of

MAX_OFFSET = 60
STATE_LIMIT = 1000


class SendWidget(TelegramMethod[Message]):
    __returning__ = Message
    __api_method__ = "sendWidget"

    chat_id: int
    html: str
    caption: str | None = None
    allow_queries: bool | None = None
    chat_data: str | None = None
    public_data: str | None = None


class AnswerWidgetQuery(TelegramMethod[bool]):
    __returning__ = bool
    __api_method__ = "answerWidgetQuery"

    widget_query_id: str
    data: str | None = None


class EditMessageWidgetData(TelegramMethod[bool]):
    __returning__ = bool
    __api_method__ = "editMessageWidgetData"

    chat_id: int
    message_id: int
    chat_data: str | None = None


WIDGET_HTML = """<style>
:root{--fill:rgba(118,118,128,.12);--on:#fff;--hair:rgba(0,0,0,.08);--raise:rgba(127,127,127,.18);--me:#2a7fd4;--mt:#fff;--bad:#d93036;--sh:rgba(0,0,0,.12);--c1:#9a9aa3;--c2:#74747c}
@media (prefers-color-scheme:dark){:root{--fill:rgba(118,118,128,.24);--on:rgba(255,255,255,.16);--hair:rgba(255,255,255,.1);--raise:rgba(127,127,127,.18);--me:#e9e9ec;--mt:#141415;--bad:#e5484d;--sh:rgba(0,0,0,.4);--c1:#3a3a40;--c2:#232326}}
body{font-family:system-ui,sans-serif;letter-spacing:-.01em}
.cv{display:flex;align-items:center;gap:8px;padding:12px;border-radius:30px;background:linear-gradient(165deg,var(--c1),var(--c2));color:#fff}
.tt{flex:1;min-width:0;text-align:center}
.big{font-size:24px;line-height:28px;font-weight:700;letter-spacing:-.02em}
.sb{font-size:13px;line-height:18px;color:rgba(255,255,255,.75);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cb{display:flex;flex:none;align-items:center;justify-content:center;min-width:38px;height:38px;padding:0;border:0;border-radius:19px;background:rgba(255,255,255,.18);color:#fff;font-size:13px;font-weight:600;transition:transform .15s}
.cb:active{transform:scale(.92)}
#z{display:none;padding:0 12px}
.sg{display:flex;margin-top:8px;padding:3px;border-radius:22px;background:var(--fill)}
.sg button{flex:1;height:34px;border:0;border-radius:19px;background:none;color:var(--tg-theme-text-color);font-size:13px;font-weight:500;transition:transform .15s}
.sg button:active{transform:scale(.95)}
.sg .a{background:var(--on);box-shadow:0 1px 4px var(--sh),0 0 0 .5px var(--hair)}
.sg .t{text-decoration:underline;text-underline-offset:3px}
.sm{margin:8px;font-size:13px;line-height:18px;color:var(--tg-theme-hint-color)}
.ls{margin-top:8px;padding:5px;border-radius:32px;background:var(--fill)}
.r{position:relative;display:flex;gap:12px;align-items:center;min-height:62px;padding:8px 14px 8px 8px;border-radius:26px}
.r+.r::before{content:"";position:absolute;top:0;left:66px;right:16px;height:.5px;background:var(--hair)}
.cu{background:var(--on)}
.cu::before,.cu+.r::before{display:none}
@media (prefers-reduced-motion:no-preference){.an .r{animation:up .3s cubic-bezier(.22,1,.36,1) both}}
@keyframes up{from{transform:translateY(8px)}to{transform:translateY(0)}}
.av{display:flex;flex:none;align-items:center;justify-content:center;width:46px;height:46px;border-radius:23px;background:var(--raise);font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}
.cu .av{background:var(--me);color:var(--mt)}
.mid{flex:1;min-width:0}
.mid b{display:block;font-size:16px;line-height:21px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mid span{display:block;font-size:13px;line-height:18px;color:var(--tg-theme-hint-color);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mid .tc{color:var(--tg-theme-subtitle-text-color)}
.end{flex:none;text-align:right;font-size:12px;line-height:16px;color:var(--tg-theme-hint-color);white-space:nowrap}
.cu .end{color:var(--me);font-weight:600}
.ps b{color:var(--tg-theme-hint-color)}
.pg{height:4px;margin-top:5px;border-radius:2px;background:var(--hair)}
.pg i{display:block;height:4px;border-radius:2px;background:var(--me)}
.cm .r{min-height:0;padding:6px 14px 6px 8px}
.cm .r+.r::before{left:58px}
.cm .av{width:38px;height:38px;border-radius:19px;font-size:17px}
.ex{margin-top:8px;padding:9px 18px;border-radius:22px;border:.5px solid rgba(229,72,77,.4);font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg{display:inline-block;margin-right:8px;font-size:12px;font-weight:400;color:var(--bad)}
.em{padding:22px 0;text-align:center;font-size:14px;color:var(--tg-theme-hint-color)}
</style>
<div class=cv><button class=cb id=p><svg width=20 height=20 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=1.7 stroke-linecap=round stroke-linejoin=round><path d="M15 18l-6-6 6-6"/></svg></button><div class=tt id=h>Загрузка…</div><button class=cb id=z>Сегодня</button><button class=cb id=n><svg width=20 height=20 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=1.7 stroke-linecap=round stroke-linejoin=round><path d="M9 18l6-6-6-6"/></svg></button></div>
<div class=sg id=s></div>
<div class=sm id=u></div>
<div id=m></div>
<script>
var W=TelegramWidget,S=null,busy=0,last=null,DN=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
function $(i){return document.getElementById(i)}
function esc(s){return String(s).replace(/[&<>]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;'}[c]})}
function mins(t){var a=String(t).split(':');return a[0]*60+(+a[1]||0)}
function nowMsk(){var d=new Date(Date.now()+10800000);return d.getUTCHours()*60+d.getUTCMinutes()}
function dur(m){var h=Math.floor(m/60),r=m%60;return h?(r?h+' ч '+r+' мин':h+' ч'):r+' мин'}
function pl(n){var a=n%10,b=n%100;return n+(a==1&&b!=11?' пара':a>1&&a<5&&(b<10||b>19)?' пары':' пар')}
function off(){return S&&S.o||0}
function load(){try{S=JSON.parse(W.chatData)}catch(e){}}
function strip(){
var o=off(),w=S.w||0,ti=w-o,box=$('s');box.innerHTML='';
DN.forEach(function(n,i){
var b=document.createElement('button');b.textContent=n;
b.className=(i==w?'a ':'')+(i==ti?'t':'');
b.onclick=function(){go('d:'+(o-w+i))};box.appendChild(b)})}
function body(an){
if(!S)return;
var o=off(),L=S.l||[],nm=nowMsk(),cur=-1,nx=-1,i,h='',done=0;
var lb=o==0?'сегодня':o==1?'завтра':o==-1?'вчера':'';
var cm=L.length+(S.x?1:0)>5;
$('z').style.display=o?'flex':'none';
$('u').style.display='none';
$('m').className=(an?'an ':'')+(cm?'cm':'');
if(o==0){
for(i=0;i<L.length;i++){
if(nm>=mins(L[i][0])&&nm<mins(L[i][1]))cur=i;else if(nm<mins(L[i][0])&&nx<0)nx=i}
done=L.length&&cur<0&&nx<0}
var sub=(S.dt||'')+(lb?' · '+lb:'')+(L.length?' · '+(done?'пары закончились':pl(L.length)):'');
$('h').innerHTML='<div class=big>'+esc(S.n||'')+'</div><div class=sb>'+esc(sub)+'</div>';
if(S.err){$('m').innerHTML='<div class=ex><b class=tg>Ошибка</b>'+esc(S.err)+'</div>';return}
if(S.x)h+='<div class=ex><b class=tg>Экзамен</b>'+esc(S.x)+'</div>';
if(!L.length)h+='<div class=ls><div class=em>Занятий нет</div></div>';
else{
h+='<div class=ls>';
L.forEach(function(a,i){
var b=mins(a[1]),s=mins(a[0]),c='',st='',pg='',rm=a[3]||'';
if(i==cur){
c=' cu';st='ещё '+dur(b-nm);var p=Math.round((nm-s)*100/(b-s));
pg='<div class=pg><i style="width:'+Math.max(4,Math.min(100,p))+'%"></i></div>'}
else if(i==nx&&s-nm<=120){st='через '+dur(s-nm)}
else if(o<0||(o==0&&nm>=b))c=' ps';
if(cm)rm=rm.replace('Аудитория ','ауд. ');
var ln=a[0]+'–'+a[1]+(rm?' · '+rm:'')+(cm&&a[5]?' · '+a[5]:'');
h+='<div class="r'+c+'" style="animation-delay:'+i*40+'ms"><div class=av>'+esc(a[4]||i+1)+'</div><div class=mid><b>'+esc(a[2])+'</b>'+(!cm&&a[5]?'<span class=tc>'+esc(a[5])+'</span>':'')+'<span>'+esc(ln)+'</span>'+pg+'</div>'+(st?'<div class=end>'+st+'</div>':'')+'</div>'});
h+='</div>'}
$('m').innerHTML=h}
function draw(an){if(S){strip();body(an)}}
function go(a){
if(busy)return;busy=1;
W.request(a).then(function(r){busy=0;var same=r.result===last;last=r.result;try{S=JSON.parse(r.result)}catch(e){}draw(!same)},function(e){busy=0;$('u').style.display='';$('u').textContent='Ошибка: '+e.code})}
$('p').onclick=function(){go('d:'+(off()-1))};
$('z').onclick=function(){go('d:0')};
$('n').onclick=function(){go('d:'+(off()+1))};
W.onEvent('chatDataChanged',function(){load();draw(1)});
setInterval(function(){if(S&&!document.hidden)body(0)},30000);
load();last=W.chatData;draw(1);
go('d:'+off());
</script>"""


def _cut(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def short_teacher(name: str) -> str:
    parts = (name or "").split()
    if len(parts) < 2 or "." in name:
        return _cut(name, 18)
    return _cut(parts[0], 14) + " " + "".join(p[0] + "." for p in parts[1:3])


def dump(payload: dict) -> str:
    stripped = False
    while True:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode()) <= STATE_LIMIT or not payload.get("l"):
            return raw
        if not stripped:
            for it in payload["l"]:
                if len(it) > 5:
                    it[5] = ""
            stripped = True
        else:
            payload["l"].pop()


async def build_day(chat_id: int, offset: int) -> dict:
    offset = max(-MAX_OFFSET, min(MAX_OFFSET, offset))
    d: date = day_of(offset)
    out = {"o": offset, "n": DAYS[d.weekday()], "dt": f"{d:%d.%m}", "w": d.weekday(), "l": []}
    b = await get_binding(chat_id)
    if not b:
        out["err"] = "Группа не выбрана. Отправьте /s и выберите группу."
        return out
    g = await get_group(b["group_id"])
    try:
        items = await load_week(g["id"], monday_of(d))
    except NoSource:
        out["err"] = "Для этой группы пока нет данных."
        return out
    except Exception:
        log.exception("Виджет: ошибка загрузки расписания")
        out["err"] = "Не удалось получить расписание."
        return out
    lessons = sorted((it for it in items if it["date"] == d.isoformat()), key=lambda x: x["startMinutes"])
    out["l"] = [
        [
            it["startTime"],
            it["endTime"],
            _cut(it.get("subjectFallback") or it.get("subjectKey") or "—", 30),
            _cut(it.get("room") or "", 20),
            it.get("lesson"),
            short_teacher(it.get("teacher") or ""),
        ]
        for it in lessons
    ]
    try:
        for e in await load_exams(g["id"]):
            if e.get("date") == d.isoformat():
                out["x"] = _cut(e.get("spec") or "—", 40)
                break
    except Exception:
        log.warning("Виджет: не удалось получить экзамены", exc_info=True)
    return out


async def send_day_widget(chat_id: int) -> None:
    payload = await build_day(chat_id, 0)
    await bot(
        SendWidget(
            chat_id=chat_id,
            html=WIDGET_HTML,
            allow_queries=True,
            chat_data=dump(payload),
        )
    )


def _get(obj, key, default=None):
    if obj is None:
        return default
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


async def handle_widget_query(wq) -> None:
    qid = str(_get(wq, "id"))
    chat_id = _get(_get(wq, "chat"), "id")
    message_id = _get(wq, "message_id")
    data = _get(wq, "data") or ""
    payload = None
    try:
        action, _, arg = data.partition(":")
        if action == "d" and chat_id is not None:
            payload = await build_day(chat_id, int(arg))
    except Exception:
        log.exception("Виджет: ошибка запроса %r", data)
    answer = dump(payload) if payload else json.dumps({"err": "Не удалось обработать запрос"}, ensure_ascii=False)
    try:
        await bot(AnswerWidgetQuery(widget_query_id=qid, data=answer))
    except Exception:
        log.warning("Виджет: не удалось ответить на запрос", exc_info=True)
    if payload and chat_id is not None and message_id is not None:
        try:
            await bot(EditMessageWidgetData(chat_id=chat_id, message_id=message_id, chat_data=answer))
        except TelegramBadRequest as e:
            if "not modified" not in str(e):
                log.warning("Виджет: не удалось сохранить состояние: %s", e)
        except Exception:
            log.warning("Виджет: не удалось сохранить состояние", exc_info=True)


class WidgetUpdates(BaseMiddleware):

    async def __call__(self, handler, event: Update, data):
        extra = getattr(event, "model_extra", None) or {}
        wq = getattr(event, "widget_query", None) or extra.get("widget_query")
        if wq is not None:
            asyncio.create_task(handle_widget_query(wq))
            return None
        if extra.get("shared_widget_query") is not None or getattr(event, "shared_widget_query", None) is not None:
            return None
        return await handler(event, data)


class UserTracker(BaseMiddleware):

    SEEN: dict[int, float] = {}
    EVERY = 600

    async def __call__(self, handler, event: Update, data):
        user = data.get("event_from_user")
        if user is not None and not user.is_bot:
            now = time.time()
            if now - self.SEEN.get(user.id, 0) > self.EVERY:
                self.SEEN[user.id] = now
                try:
                    await touch_user(user.id)
                except Exception:
                    log.warning("Учёт пользователя %s не удался", user.id, exc_info=True)
        return await handler(event, data)
