"""Веб-сервис боевой защиты: Mini App с Yandex SmartCaptcha + регистрация участия."""
import logging
import os

from aiogram import Bot
from aiogram.utils.web_app import safe_parse_webapp_init_data
from aiohttp import web

from . import texts
from .config import settings
from .db import repo
from .db.base import Session
from .db.models import STATUS_PUBLISHED
from .services import publisher, smartcaptcha
from .services.participation import maybe_autodraw
from .services.subscription import missing_subscriptions

logger = logging.getLogger(__name__)

_PAGE = """<!doctype html>
<html lang="ru"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Проверка</title>
<script src="/tgwebapp.js?v=2"></script>
<style>
  body{{font-family:-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;padding:28px 20px;
       background:var(--tg-theme-bg-color,#fff);color:var(--tg-theme-text-color,#000);
       display:flex;flex-direction:column;align-items:center;gap:18px;text-align:center}}
  h2{{margin:6px 0 0;font-size:20px}}
  #status{{color:var(--tg-theme-hint-color,#777);min-height:20px;font-size:15px}}
</style></head>
<body>
<h2>Подтвердите участие</h2>
<div id="status">Отметьте, что вы не робот.</div>
<div id="captcha-container"></div>
<script>
  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg) {{ try {{ tg.ready(); tg.expand(); }} catch (e) {{}} }}
  const status = document.getElementById('status');
  function onToken(token){{
    status.textContent = 'Проверяем…';
    fetch('/api/participate', {{
      method:'POST', headers:{{'Content-Type':'application/json'}},
      body: JSON.stringify({{init_data: (tg && tg.initData) || '', token: token}})
    }}).then(r => r.json()).then(d => {{
      status.textContent = d.message || (d.ok ? 'Готово!' : 'Не получилось');
      if (d.ok && tg) setTimeout(() => tg.close(), 1800);
    }}).catch(() => {{ status.textContent = 'Ошибка сети, попробуйте ещё раз.'; }});
  }}
  function onloadFunction(){{
    if (window.smartCaptcha) {{
      window.smartCaptcha.render('captcha-container', {{
        sitekey: '{sitekey}', callback: onToken, hl: 'ru'
      }});
    }}
  }}
</script>
<script src="https://smartcaptcha.yandexcloud.net/captcha.js?render=onload&onload=onloadFunction" defer></script>
</body></html>"""


async def index(request: web.Request) -> web.Response:
    if not settings.smartcaptcha_sitekey:
        return web.Response(text="SmartCaptcha не настроена", status=503)
    return web.Response(
        text=_PAGE.format(sitekey=settings.smartcaptcha_sitekey), content_type="text/html"
    )


async def healthz(request: web.Request) -> web.Response:
    return web.Response(text="ok")


# telegram-web-app.js раздаём со своего домена: telegram.org в РФ блокируется,
# а внешний скрипт в <head> стопорил отрисовку всей страницы.
_TG_WEBAPP_JS = os.path.join(os.getcwd(), "telegram-web-app.js")


async def tg_webapp_js(request: web.Request) -> web.Response:
    if not os.path.exists(_TG_WEBAPP_JS):
        raise web.HTTPNotFound()
    return web.FileResponse(
        _TG_WEBAPP_JS,
        headers={
            "Content-Type": "application/javascript; charset=utf-8",
            "Cache-Control": "no-cache",
        },
    )


async def participate(request: web.Request) -> web.Response:
    bot: Bot = request.app["bot"]
    scheduler = request.app["scheduler"]

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "message": "Некорректный запрос."}, status=400)

    init_data = data.get("init_data") or ""
    token = data.get("token") or ""

    # 1) Подлинность Telegram-аккаунта (подпись initData токеном бота)
    try:
        wad = safe_parse_webapp_init_data(settings.bot_token, init_data)
    except Exception:
        return web.json_response(
            {"ok": False, "message": "Не удалось подтвердить Telegram-аккаунт."}, status=403
        )
    user = wad.user
    if user is None:
        return web.json_response({"ok": False, "message": "Нет данных пользователя."}, status=403)

    start_param = wad.start_param or ""
    if not (start_param.startswith("ga_") and start_param[3:].isdigit()):
        return web.json_response({"ok": False, "message": "Некорректная ссылка."}, status=400)
    gid = int(start_param[3:])

    # 2) SmartCaptcha
    remote_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or request.remote
    )
    if not await smartcaptcha.verify(token, remote_ip):
        return web.json_response({"ok": False, "message": "Проверка не пройдена. Попробуйте ещё раз."})

    # 3) Регистрация участия
    full_name = " ".join(p for p in (user.first_name, user.last_name) if p) or None
    async with Session() as session:
        g = await repo.get_giveaway(session, gid)
        if not g or g.status != STATUS_PUBLISHED:
            return web.json_response({"ok": False, "message": texts.GIVEAWAY_NOT_ACTIVE_MSG})

        await repo.upsert_user_raw(session, user.id, user.username, full_name)

        if await repo.is_participant(session, gid, user.id):
            await session.commit()
            return web.json_response({"ok": True, "message": texts.ALREADY_JOINED_MSG})

        if g.required_channels:
            missing = await missing_subscriptions(bot, user.id, g.required_channels)
            if missing:
                names = ", ".join(
                    (c.ref if c.ref.startswith("@") else (c.title or c.ref)) for c in missing
                )
                return web.json_response({"ok": False, "message": "Сначала подпишитесь: " + names})

        added = await repo.add_participant(session, gid, user.id)
        await session.commit()
        if not added:
            return web.json_response({"ok": True, "message": texts.ALREADY_JOINED_MSG})

        count = await repo.count_participants(session, gid)
        await publisher.update_counter(bot, g, count)
        await maybe_autodraw(session, bot, scheduler, g)
        return web.json_response({"ok": True, "message": texts.CAPTCHA_PASSED})


def create_app(bot: Bot, scheduler) -> web.Application:
    app = web.Application()
    app["bot"] = bot
    app["scheduler"] = scheduler
    app.router.add_get("/", index)
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/tgwebapp.js", tg_webapp_js)
    app.router.add_post("/api/participate", participate)
    return app
