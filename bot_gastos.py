from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
import json
import os
import asyncio
import logging
import aiohttp
from aiohttp import web

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)

TOKEN = os.environ["TOKEN"]
RENDER_URL = os.environ.get("RENDER_EXTERNAL_URL")
PORT = int(os.environ.get("PORT", 10000))
DATA_FILE = "deuda.json"

if not os.path.exists(DATA_FILE):
    with open(DATA_FILE, "w") as f:
        json.dump([], f)

def leer_datos():
    with open(DATA_FILE, "r") as f:
        return json.load(f)

def guardar_datos(lista):
    with open(DATA_FILE, "w") as f:
        json.dump(lista, f)

# -----------------------
# Comandos del bot
# -----------------------
async def gastamos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 1:
        await update.message.reply_text("Uso: /gastamos <monto> [nota opcional]")
        return
    try:
        cantidad = float(context.args[0])
    except ValueError:
        await update.message.reply_text("El primer argumento debe ser un número.")
        return
    nota = " ".join(context.args[1:]) if len(context.args) > 1 else ""
    usuario = update.message.from_user.username or update.message.from_user.first_name
    datos = leer_datos()
    datos.append({"usuario": usuario, "cantidad": cantidad, "nota": nota, "tipo": "gasto"})
    guardar_datos(datos)
    total_gastos = sum(d["cantidad"] for d in datos if d.get("tipo", "gasto") == "gasto")
    await update.message.reply_text(f"✅ Gasto de ${cantidad} agregado por {usuario}.\nTotal gastado: ${total_gastos}")

async def abono(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 1:
        await update.message.reply_text("Uso: /abono <monto> [nota opcional]")
        return
    try:
        cantidad = float(context.args[0])
    except ValueError:
        await update.message.reply_text("El primer argumento debe ser un número.")
        return
    nota = " ".join(context.args[1:]) if len(context.args) > 1 else ""
    usuario = update.message.from_user.username or update.message.from_user.first_name
    datos = leer_datos()
    datos.append({"usuario": usuario, "cantidad": cantidad, "nota": nota, "tipo": "abono"})
    guardar_datos(datos)
    await update.message.reply_text(f"💸 Abono de ${cantidad} registrado por {usuario}.")

async def deuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = leer_datos()
    total = sum(d["cantidad"] for d in datos if d.get("tipo", "gasto") == "gasto")
    await update.message.reply_text(f"Total gastado entre todos: ${total}")

async def dividir(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = leer_datos()
    if not datos:
        await update.message.reply_text("No hay gastos registrados.")
        return

    gasto_por_usuario = {}
    for d in datos:
        if d.get("tipo", "gasto") == "gasto":
            gasto_por_usuario[d["usuario"]] = gasto_por_usuario.get(d["usuario"], 0) + d["cantidad"]

    if not gasto_por_usuario:
        await update.message.reply_text("No hay gastos registrados.")
        return

    abono_por_usuario = {}
    for d in datos:
        if d.get("tipo") == "abono":
            abono_por_usuario[d["usuario"]] = abono_por_usuario.get(d["usuario"], 0) + d["cantidad"]

    total = sum(gasto_por_usuario.values())
    promedio = total / len(gasto_por_usuario)

    balance = {}
    for usuario in gasto_por_usuario:
        balance[usuario] = gasto_por_usuario[usuario] - promedio + abono_por_usuario.get(usuario, 0)

    for usuario in abono_por_usuario:
        if usuario not in balance:
            balance[usuario] = -promedio + abono_por_usuario[usuario]

    mensaje = "📊 Balance de pagos:\n\n"
    for usuario, saldo in balance.items():
        if saldo > 0:
            mensaje += f"✅ {usuario} debería recibir ${round(saldo, 2)}\n"
        elif saldo < 0:
            mensaje += f"🔴 {usuario} debería pagar ${round(abs(saldo), 2)}\n"
        else:
            mensaje += f"⚖️ {usuario} está equilibrado\n"

    await update.message.reply_text(mensaje)

async def datosdeuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = leer_datos()
    if not datos:
        await update.message.reply_text("No hay registros.")
        return

    mensaje = "📋 Desglose completo:\n\n"
    for d in datos:
        nota = f" - {d['nota']}" if d.get("nota") else ""
        tipo = "💸 ABONO" if d.get("tipo") == "abono" else "🛒 Gasto"
        mensaje += f"{tipo} | {d['usuario']}: ${d['cantidad']}{nota}\n"

    await update.message.reply_text(mensaje)

async def resetdeuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    guardar_datos([])
    await update.message.reply_text("🔄 Deuda reiniciada a 0.")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto = (
        "🤖 Comandos disponibles:\n\n"
        "/gastamos <monto> [nota] — Registra un gasto tuyo (compartido entre todos)\n"
        "/abono <monto> [nota] — Registra un pago parcial que hiciste\n"
        "/deuda — Muestra el total gastado entre todos\n"
        "/dividir — Muestra quién debe pagarle a quién y cuánto\n"
        "/datosdeuda — Muestra el desglose completo de gastos y abonos\n"
        "/resetdeuda — Reinicia todo a cero\n"
        "/help — Muestra este mensaje"
    )
    await update.message.reply_text(texto)

# -----------------------
# Utilidades
# -----------------------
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