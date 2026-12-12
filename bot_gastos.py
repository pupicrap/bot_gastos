import logging
import os
import asyncio
import aiohttp
from aiohttp import web

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)

background_tasks = set()

def spawn(coro):
    """Crea una tarea y guarda la referencia para que no la borre el GC."""
    t = asyncio.create_task(coro)
    background_tasks.add(t)
    t.add_done_callback(background_tasks.discard)
    return t

async def on_error(update, context):
    logging.error("Error en handler", exc_info=context.error)

def polling_error_cb(exc):
    logging.error("Error de polling: %r", exc)

# -----------------------
# Keep-alive
# -----------------------
async def keep_awake():
    if not RENDER_URL:
        return
    await asyncio.sleep(60)
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        while True:
            try:
                async with session.get(RENDER_URL) as resp:
                    await resp.read()
                logging.info("Ping OK")
            except Exception as e:
                logging.warning("Error ping auto: %s", e)
            await asyncio.sleep(600)

# -----------------------
# Web server: "/" refleja el estado real del polling
# -----------------------
async def web_server(app_bot):
    async def handle_root(request):
        if app_bot.updater.running:
            return web.Response(text="Bot awake!")
        return web.Response(text="Polling caído", status=503)

    app_web = web.Application()
    app_web.add_routes([web.get("/", handle_root)])
    runner = web.AppRunner(app_web)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logging.info("Web server corriendo en puerto %s", PORT)

# -----------------------
# Watchdog: reinicia el polling o el proceso entero
# -----------------------
async def watchdog(app_bot):
    fallos = 0
    while True:
        await asyncio.sleep(60)
        try:
            if not app_bot.updater.running:
                logging.warning("Polling caído, reiniciando...")
                await app_bot.updater.start_polling(error_callback=polling_error_cb)
            await app_bot.bot.get_me()  # verifica conexión y token
            fallos = 0
        except Exception:
            fallos += 1
            logging.exception("Watchdog falló (%s/3)", fallos)
            if fallos >= 3:
                logging.critical("Reiniciando el proceso para que Render lo levante de nuevo")
                os._exit(1)

# -----------------------
# Main
# -----------------------
async def main():
    app_bot = ApplicationBuilder().token(TOKEN).build()
    app_bot.add_handler(CommandHandler("gastamos", gastamos))
    app_bot.add_handler(CommandHandler("abono", abono))
    app_bot.add_handler(CommandHandler("deuda", deuda))
    app_bot.add_handler(CommandHandler("dividir", dividir))
    app_bot.add_handler(CommandHandler("datosdeuda", datosdeuda))
    app_bot.add_handler(CommandHandler("resetdeuda", resetdeuda))
    app_bot.add_handler(CommandHandler("help", help_command))
    app_bot.add_error_handler(on_error)

    await app_bot.initialize()
    await app_bot.start()
    await app_bot.updater.start_polling(
        drop_pending_updates=True,
        error_callback=polling_error_cb,
    )

    await web_server(app_bot)
    spawn(keep_awake())
    spawn(watchdog(app_bot))
    logging.info("Bot iniciado beep beep!")

    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())