import email
import imaplib
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta
import holidays
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# ==============================================================================
# 1. WEBHOOKS DE GOOGLE CHAT (General + Opcionales por ambiente)
# ==============================================================================
# Si dejas WEBHOOK_PRODUCTIVO, WEBHOOK_TECNICOS o WEBHOOK_EMERGENCIA vacíos,
# todos usarán GOOGLE_CHAT_WEBHOOK por defecto. Si más adelante quieres enviar
# uno a otro espacio, solo defines su variable/secret correspondiente.

GOOGLE_CHAT_WEBHOOK_DEFAULT = os.getenv("GOOGLE_CHAT_WEBHOOK") or "https://chat.googleapis.com/v1/spaces/AAQA32cRTYY/messages?key=AIzaSyDdI0hCZtE6vySjMm-WEfRq3CPzqKqqsHI&token=EeyVrPi97bg-sJiwwMF6p41XlC8w5BkUAUEiM2TUYxo"

# ==============================================================================
# 2. CONFIGURACIÓN ORDENADA DE LOS 3 MONITOREOS
# ==============================================================================

MONITOREOS = [
    {
        "nombre": "Zenith Productivo",
        "url": os.getenv("URL_PROD") or "https://zenith.asopagos.com:8444/ASOPAGOS/faces/jsp/login.jsp",
        "app_user": os.getenv("USER_PROD") or "stiven.martinez",
        "app_pass": os.getenv("PASS_PROD") or "ZSti43$Her*=",
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_PROD") or "stiven.martinez@asopagos.com",
        "email_pass": os.getenv("EMAIL_PASS_PROD") or "kfwsxulyolkllkso",
        "otp_from": "prestacionfosfec.com",
        "webhook": os.getenv("WEBHOOK_PRODUCTIVO") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": True,
    },
    {
        "nombre": "Zenith Tecnicos",
        "url": os.getenv("URL_TEC") or "https://zenithtecnicos.asopagos.com/ASOPAGOS/faces/jsp/login.jsp",
        "app_user": os.getenv("USER_TEC") or "stiven.martinez",
        "app_pass": os.getenv("PASS_TEC") or "ZSti43$Her*=",
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_TEC") or "stiven.martinez@asopagos.com",
        "email_pass": os.getenv("EMAIL_PASS_TEC") or "kfwsxulyolkllkso",
        "otp_from": "prestacionfosfec.com",
        "webhook": os.getenv("WEBHOOK_TECNICOS") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": True,
    },
    {
        "nombre": "Zenith Emergencia 1417",
        "url": os.getenv("URL_EMER") or "https://emergencia1417.asopagos.com/EMERGENCIA1417/faces/jsp/login.jsp",
        "app_user": os.getenv("USER_EMER") or "stiven.martinez",
        "app_pass": os.getenv("PASS_EMER") or "ZSti43$Her{?",
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_EMER") or "stiven.martinez@asopagos.com",
        "email_pass": os.getenv("EMAIL_PASS_EMER") or "kfwsxulyolkllkso",
        "otp_from": "prestacionfosfec.com",
        "webhook": os.getenv("WEBHOOK_EMERGENCIA") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": False,  
    },
]

# ==============================================================================
# NOTIFICACIONES A GOOGLE CHAT
# ==============================================================================

def notificar_google_chat(webhook_url: str, nombre_plataforma: str, exitoso: bool, detalle: str):
    """Envía el anuncio individual de cada monitoreo a su Webhook configurado."""
    if not webhook_url or "PEGA_AQUI" in webhook_url:
        print(f"[!] Webhook no configurado para '{nombre_plataforma}'. Omitiendo notificación.")
        return

    tz_colombia = timezone(timedelta(hours=-5))
    hora_actual = datetime.now(tz_colombia).strftime("%Y-%m-%d %I:%M:%S %p")

    if exitoso:
        texto = (
            f"✅ *Login {nombre_plataforma}: EXITOSO*\n"
            f"📅 *Hora:* {hora_actual}\n"
            f"ℹ️ *Detalle:* {detalle}"
        )
    else:
        texto = (
            f"🚨 *ALERTA: Fallo en Monitoreo {nombre_plataforma}*\n"
            f"📅 *Hora:* {hora_actual}\n"
            f"⚠️ *Error reportado:* {detalle}"
        )

    payload = json.dumps({"text": texto}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json; charset=UTF-8"}
    )

    max_intentos = 3
    for intento in range(1, max_intentos + 1):
        try:
            print(f"[*] Enviando alerta de '{nombre_plataforma}' a Google Chat (Intento {intento}/{max_intentos})...")
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status == 200:
                    print(f"[+] Notificación de '{nombre_plataforma}' enviada con éxito.")
                    return
        except Exception as e:
            print(f"[-] Intento {intento} fallido al notificar ({e}).")
            if intento < max_intentos:
                time.sleep(3)
            else:
                print(f"[-] No se pudo entregar la notificación de '{nombre_plataforma}' tras {max_intentos} intentos.")

# ==============================================================================
# VALIDACIÓN DE DÍAS FESTIVOS (COLOMBIA)
# ==============================================================================

def es_dia_festivo_colombia():
    """Valida si en la fecha actual de Colombia (UTC-5) es día festivo nacional."""
    tz_colombia = timezone(timedelta(hours=-5))
    hoy_colombia = datetime.now(tz_colombia).date()
    festivos_colombia = holidays.country_holidays("CO")

    if hoy_colombia in festivos_colombia:
        nombre_festivo = festivos_colombia.get(hoy_colombia)
        print(f"[*] Hoy ({hoy_colombia}) es festivo en Colombia: '{nombre_festivo}'.")
        print("[*] Clúster apagado según programación operativa. Omitiendo ejecución.")
        return True
    return False

# ==============================================================================
# GESTIÓN Y LECTURA DEL OTP POR IMAP
# ==============================================================================

def _conectar_imap(imap_server: str, email_user: str, email_pass: str):
    mail = imaplib.IMAP4_SSL(imap_server)
    mail.login(email_user, email_pass)

    status, _ = mail.select('"[Gmail]/Todos"')
    if status != "OK":
        status, _ = mail.select('"[Gmail]/All Mail"')
    if status != "OK":
        mail.select("INBOX")
    return mail

def limpiar_otps_anteriores(objetivo: dict):
    """Elimina correos OTP viejos del buzón específico antes de solicitar uno nuevo."""
    try:
        mail = _conectar_imap(objetivo["imap_server"], objetivo["email_user"], objetivo["email_pass"])
        criterio = f'(FROM "{objetivo["otp_from"]}")'
        _, viejos = mail.search(None, criterio)
        ids_viejos = viejos[0].split()
        if ids_viejos:
            print(f"[*] [{objetivo['nombre']}] Limpiando {len(ids_viejos)} correo(s) OTP anterior(es) en {objetivo['email_user']}...")
            for mid in ids_viejos:
                mail.store(mid, "+FLAGS", "\\Deleted")
            mail.expunge()
        mail.close()
        mail.logout()
    except Exception as e:
        print(f"[!] Advertencia al limpiar correos previos en {objetivo['email_user']}: {e}")

def extraer_otp_correo(objetivo: dict, timeout_segundos: int = 60):
    """Espera el nuevo correo OTP en el buzón del objetivo y extrae el código de 6 dígitos."""
    print(f"[*] [{objetivo['nombre']}] Esperando OTP en {objetivo['email_user']}...")

    try:
        mail = _conectar_imap(objetivo["imap_server"], objetivo["email_user"], objetivo["email_pass"])
        criterio = f'(FROM "{objetivo["otp_from"]}")'
        inicio = time.time()

        while time.time() - inicio < timeout_segundos:
            time.sleep(4)
            mail.noop()

            status, messages = mail.search(None, criterio)
            mail_ids = messages[0].split()

            if mail_ids:
                ultimo_id = mail_ids[-1]
                _, data = mail.fetch(ultimo_id, "(RFC822)")
                msg = email.message_from_bytes(data[0][1])

                cuerpo = ""
                if msg.is_multipart():
                    for part in msg.walk():
                        tipo = part.get_content_type()
                        if tipo in ["text/plain", "text/html"]:
                            payload = part.get_payload(decode=True)
                            if payload:
                                cuerpo += payload.decode(errors="ignore") + " "
                else:
                    payload = msg.get_payload(decode=True)
                    if payload:
                        cuerpo = payload.decode(errors="ignore")

                matches_frase = re.findall(r"código de verificación es:\s*(\d{6})", cuerpo, re.IGNORECASE)
                if matches_frase:
                    codigo = matches_frase[-1]
                else:
                    todos_codigos = re.findall(r"\b\d{6}\b", cuerpo)
                    codigo = todos_codigos[-1] if todos_codigos else None

                if codigo:
                    print(f"[+] [{objetivo['nombre']}] Código OTP detectado: {codigo}")
                    try:
                        mail.close()
                        mail.logout()
                    except Exception:
                        pass
                    return codigo

        try:
            mail.close()
            mail.logout()
        except Exception:
            pass

    except Exception as e:
        print(f"[-] Error al consultar IMAP ({objetivo['email_user']}): {e}")

    return None

# ==============================================================================
# FLUJO DE NAVEGACIÓN POR PLATAFORMA (CON REINTENTOS)
# ==============================================================================

def intentar_login_unico(objetivo: dict, numero_intento: int) -> tuple[bool, str]:
    """Ejecuta un intento completo de inicio de sesión para una plataforma."""
    nombre = objetivo["nombre"]
    nombre_archivo = re.sub(r"[^a-zA-Z0-9_-]", "_", nombre)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        page = context.new_page()

        try:
            print(f"[*] [{nombre} | Intento {numero_intento}] Abriendo página de login...")
            try:
                page.goto(objetivo["url"], timeout=35000, wait_until="networkidle")
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado al cargar la página de login (35s).")

            # 1. Credenciales
            print(f"[*] [{nombre} | Intento {numero_intento}] Diligenciando credenciales...")
            page.fill('[id="loginForm:itCedula"]', objetivo["app_user"])
            page.fill('[id="loginForm:isPasswordLogin"]', objetivo["app_pass"])

            # 2. Limpiar correos OTP viejos justo antes de solicitar el nuevo
            limpiar_otps_anteriores(objetivo)

            # 3. Enviar formulario
            print(f"[*] [{nombre} | Intento {numero_intento}] Enviando formulario inicial...")
            page.click('[id="loginForm:cbIngresarLogin"]')

            # Espera inicial para dar margen a que el servidor despache el correo OTP
            print(f"[*] [{nombre} | Intento {numero_intento}] Esperando 10s para recepción de correo...")
            page.wait_for_timeout(10000)

            # 4. Esperar pantalla de OTP
            print(f"[*] [{nombre} | Intento {numero_intento}] Esperando pantalla de OTP...")
            try:
                page.wait_for_selector('[id="fAutenticacion:itCedula"]', timeout=25000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado esperando la pantalla de solicitud de OTP (25s).")

            # 5. Obtener OTP de Gmail
            codigo_otp = extraer_otp_correo(objetivo, timeout_segundos=60)
            if not codigo_otp:
                raise TimeoutError(f"No se encontró el código OTP en {objetivo['email_user']} dentro de los 60s.")

            # 6. Digitar OTP y validar
            print(f"[*] [{nombre} | Intento {numero_intento}] Ingresando código OTP...")
            campo_otp = page.locator('[id="fAutenticacion:itCedula"]')
            campo_otp.click()
            campo_otp.fill("")
            campo_otp.press_sequentially(codigo_otp, delay=100)

            print(f"[*] [{nombre} | Intento {numero_intento}] Validando código OTP...")
            try:
                with page.expect_response(lambda r: r.status in [200, 302], timeout=20000):
                    page.click('[id="fAutenticacion:btnConsumirCodigo"]')
            except PlaywrightTimeoutError:
                raise TimeoutError("El servidor no respondió tras enviar el código OTP (20s).")

            # 7. Validar ingreso confirmando presencia del botón Salir
            print(f"[*] [{nombre} | Intento {numero_intento}] Confirmando ingreso...")
            try:
                page.wait_for_selector('[id="fAplicaciones:cbSalir"]', timeout=45000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado esperando la pantalla principal tras validar OTP (45s).")

            print(f"[+] [{nombre} | Intento {numero_intento}] Inicio de sesión completado con éxito.")

            # 8. Cerrar sesión si aplica para este ambiente
            if objetivo.get("cerrar_sesion", True):
                page.click('[id="fAplicaciones:cbSalir"]')
                page.wait_for_timeout(2000)

            return True, "Inicio de sesión completado de forma exitosa."

        except Exception as e:
            error_mensaje = str(e)
            print(f"[-] [{nombre} | Intento {numero_intento}] Fallo: {error_mensaje}")
            try:
                ruta_captura = f"error_{nombre_archivo}.png"
                page.screenshot(path=ruta_captura, full_page=True)
                print(f"[*] Captura guardada como '{ruta_captura}'.")
            except Exception:
                pass
            return False, error_mensaje

        finally:
            browser.close()


def evaluar_plataforma_con_reintentos(objetivo: dict, max_intentos: int = 3, espera_entre_intentos: int = 12) -> bool:
    """Reintenta hasta 3 veces un ambiente y envía su alerta independiente a Google Chat."""
    nombre = objetivo["nombre"]
    ultimo_error = "Error desconocido"

    for intento in range(1, max_intentos + 1):
        print(f"\n--- [{nombre}] Intento {intento} de {max_intentos} ---")
        exitoso, detalle = intentar_login_unico(objetivo, intento)

        if exitoso:
            msg_exito = f"{detalle} (Completado en intento {intento}/{max_intentos})."
            notificar_google_chat(objetivo["webhook"], nombre, exitoso=True, detalle=msg_exito)
            return True

        ultimo_error = f"(Fallo tras {intento}/{max_intentos} intentos) {detalle}"

        if intento < max_intentos:
            print(f"[*] Esperando {espera_entre_intentos}s antes de reintentar '{nombre}'...")
            time.sleep(espera_entre_intentos)

    # Agotó los 3 intentos -> anuncia el fallo y continúa con la siguiente plataforma
    notificar_google_chat(objetivo["webhook"], nombre, exitoso=False, detalle=ultimo_error)
    return False


def ejecutar_suite_monitoreos():
    if es_dia_festivo_colombia():
        sys.exit(0)

    resultados = []

    for indice, objetivo in enumerate(MONITOREOS, start=1):
        print("\n========================================================")
        print(f" MONITOREO {indice}/{len(MONITOREOS)}: {objetivo['nombre']}")
        print("========================================================")

        exito = evaluar_plataforma_con_reintentos(objetivo, max_intentos=3, espera_entre_intentos=12)
        resultados.append(exito)

        # Pausa de 5 segundos antes de pasar al siguiente ambiente
        if indice < len(MONITOREOS):
            time.sleep(5)

    # Si al menos uno falló, finaliza con código 1 para que GitHub Actions marque fallo y suba las capturas
    if not all(resultados):
        print("\n[!] Finalizado: uno o más monitoreos reportaron fallo.")
        sys.exit(1)

    print("\n[+] Finalizado: los 3 monitoreos respondieron exitosamente.")
    sys.exit(0)


# ==============================================================================
# PUNTO DE ENTRADA PRINCIPAL
# ==============================================================================
if __name__ == "__main__":
    ejecutar_suite_monitoreos()