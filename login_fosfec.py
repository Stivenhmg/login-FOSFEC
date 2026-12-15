import email
import html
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

ARCHIVO_ESTADO = "estado_zenith.json"

# Ventanas de 10 minutos (Colombia) para enviar el reporte de confirmación [✅ Up]
# Formato: ("ETIQUETA", hora_inicio, min_inicio, hora_fin, min_fin)
VENTANAS_REPORTE_OK = [
    ("MANANA", 6, 30, 6, 40),    # 6:30 AM a 6:40 AM
    ("TARDE", 14, 30, 14, 40),   # 2:30 PM a 2:40 PM
]

# Carga de secretos desde variables de entorno (GitHub Secrets)
GOOGLE_CHAT_WEBHOOK_DEFAULT = os.getenv("GOOGLE_CHAT_WEBHOOK", "")
EMAIL_USER_DEFAULT = os.getenv("EMAIL_USER", "")
EMAIL_PASS_DEFAULT = os.getenv("EMAIL_PASS", "")

# Configuración de los 3 monitoreos
MONITOREOS = [
    {
        "nombre": "Zenith Productivo",
        "ambiente": "FOSFEC PRODUCCION CAJAS",
        "etiqueta_estado": "Estado Login Productivo",
        "url": os.getenv("URL_PROD", ""),
        "app_user": os.getenv("USER_PROD", ""),
        "app_pass": os.getenv("PASS_PROD", ""),
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_PROD") or EMAIL_USER_DEFAULT,
        "email_pass": os.getenv("EMAIL_PASS_PROD") or EMAIL_PASS_DEFAULT,
        "otp_from": os.getenv("OTP_FROM", "prestacionfosfec.com"),
        "webhook": os.getenv("WEBHOOK_PRODUCTIVO") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": True,
    },
    {
        "nombre": "Zenith Tecnicos",
        "ambiente": "FOSFEC TECNICOS",
        "etiqueta_estado": "Estado Login Técnicos",
        "url": os.getenv("URL_TEC", ""),
        "app_user": os.getenv("USER_TEC", ""),
        "app_pass": os.getenv("PASS_TEC", ""),
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_TEC") or EMAIL_USER_DEFAULT,
        "email_pass": os.getenv("EMAIL_PASS_TEC") or EMAIL_PASS_DEFAULT,
        "otp_from": os.getenv("OTP_FROM", "prestacionfosfec.com"),
        "webhook": os.getenv("WEBHOOK_TECNICOS") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": True,
    },
    {
        "nombre": "Zenith Emergencia 1417",
        "ambiente": "FOSFEC EMERGENCIA 1417",
        "etiqueta_estado": "Estado Login Emergencia 1417",
        "url": os.getenv("URL_EMER", ""),
        "app_user": os.getenv("USER_EMER", ""),
        "app_pass": os.getenv("PASS_EMER", ""),
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_EMER") or EMAIL_USER_DEFAULT,
        "email_pass": os.getenv("EMAIL_PASS_EMER") or EMAIL_PASS_DEFAULT,
        "otp_from": os.getenv("OTP_FROM", "prestacionfosfec.com"),
        "webhook": os.getenv("WEBHOOK_EMERGENCIA") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": False,
    },
]


# Retorna la fecha y hora actual en Colombia (UTC-5)
def ahora_colombia() -> datetime:
    return datetime.now(timezone(timedelta(hours=-5)))


# Retorna el identificador único del turno si la hora actual cae en una ventana programada (ej: "2026-12-15_MANANA")
def obtener_clave_ventana_actual(ahora: datetime) -> str:
    minutos_dia = ahora.hour * 60 + ahora.minute
    fecha_str = ahora.strftime("%Y-%m-%d")

    for etiqueta, h_ini, m_ini, h_fin, m_fin in VENTANAS_REPORTE_OK:
        inicio = h_ini * 60 + m_ini
        fin = h_fin * 60 + m_fin
        if inicio <= minutos_dia <= fin:
            return f"{fecha_str}_{etiqueta}"
    return ""


# Valida que los secretos mínimos existan antes de iniciar
def validar_configuracion():
    for obj in MONITOREOS:
        faltantes = [k for k in ("url", "app_user", "app_pass", "email_user", "email_pass", "webhook") if not obj.get(k)]
        if faltantes:
            print(f"[!] Error de configuración en '{obj['nombre']}': faltan Secrets ({', '.join(faltantes)}).")
            sys.exit(1)


# Lee el historial de estados y marcas de último reporte OK
def cargar_estados_previos() -> dict:
    if os.path.exists(ARCHIVO_ESTADO):
        try:
            with open(ARCHIVO_ESTADO, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


# Guarda el estado actual para compararlo en la próxima ejecución
def guardar_estados_actuales(estados: dict):
    try:
        with open(ARCHIVO_ESTADO, "w", encoding="utf-8") as f:
            json.dump(estados, f, indent=2)
    except Exception as e:
        print(f"[!] No se pudo guardar el archivo de estado: {e}")


# Envía el mensaje compacto a Google Chat
def notificar_google_chat(objetivo: dict, exitoso: bool, detalle: str):
    webhook_url = objetivo["webhook"]
    nombre_plataforma = objetivo["nombre"]

    if not webhook_url:
        print(f"[!] Webhook no configurado para '{nombre_plataforma}'.")
        return

    ambiente = objetivo["ambiente"]
    etiqueta_estado = objetivo["etiqueta_estado"]

    if exitoso:
        texto = f"[{ambiente} | {etiqueta_estado}] [✅ Up] Funcional - {detalle}"
    else:
        texto = f"[{ambiente} | {etiqueta_estado}] [🔴 Down] No funcional - {detalle}"

    payload = json.dumps({"text": texto}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json; charset=UTF-8"}
    )

    for intento in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    print(f"[+] Alerta enviada para '{nombre_plataforma}'.")
                    return
        except Exception as e:
            if intento < 3:
                time.sleep(1.5)
            else:
                print(f"[-] Error enviando notificación ({nombre_plataforma}): {e}")


# Valida si hoy es día festivo nacional en Colombia (UTC-5)
def es_dia_festivo_colombia() -> bool:
    hoy_colombia = ahora_colombia().date()
    festivos_colombia = holidays.country_holidays("CO")

    if hoy_colombia in festivos_colombia:
        print(f"[*] Hoy ({hoy_colombia}) es festivo en Colombia: '{festivos_colombia.get(hoy_colombia)}'. Omitiendo.")
        return True
    return False


# Conecta al buzón IMAP y selecciona la carpeta principal de Gmail
def _conectar_imap(imap_server: str, email_user: str, email_pass: str):
    mail = imaplib.IMAP4_SSL(imap_server)
    mail.login(email_user, email_pass)

    status, _ = mail.select('"[Gmail]/Todos"')
    if status != "OK":
        status, _ = mail.select('"[Gmail]/All Mail"')
    if status != "OK":
        mail.select("INBOX")
    return mail


# Devuelve los IDs actuales del remitente en Gmail
def _obtener_ids_existentes(mail, remitente_otp: str) -> set:
    status, messages = mail.search(None, f'(FROM "{remitente_otp}")')
    if status == "OK" and messages[0]:
        return set(messages[0].split())
    return set()


# Limpia correos viejos y devuelve los IDs existentes antes de solicitar el nuevo OTP
def preparar_buzon_antes_de_otp(objetivo: dict) -> set:
    ids_restantes = set()
    try:
        mail = _conectar_imap(objetivo["imap_server"], objetivo["email_user"], objetivo["email_pass"])
        ids_viejos = _obtener_ids_existentes(mail, objetivo["otp_from"])

        if ids_viejos:
            for mid in ids_viejos:
                res, _ = mail.copy(mid, '"[Gmail]/Papelera"')
                if res != "OK":
                    mail.copy(mid, '"[Gmail]/Trash"')
                mail.store(mid, "+FLAGS", "\\Deleted")
            mail.expunge()

        mail.noop()
        ids_restantes = _obtener_ids_existentes(mail, objetivo["otp_from"])
        mail.close()
        mail.logout()
    except Exception as e:
        print(f"[!] Advertencia limpiando buzón IMAP: {e}")

    return ids_restantes


# Elimina estilos y etiquetas HTML para evitar capturar falsos códigos numéricos
def _limpiar_html(texto_html: str) -> str:
    texto = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", texto_html, flags=re.DOTALL | re.IGNORECASE)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = html.unescape(texto)
    return re.sub(r"\s+", " ", texto).strip()


# Espera estrictamente un correo nuevo (ID no presente en ids_previos) y extrae el código OTP
def extraer_otp_correo(objetivo: dict, ids_previos: set, timeout_segundos: int = 50):
    print(f"[*] [{objetivo['nombre']}] Esperando nuevo OTP en buzón IMAP...")
    try:
        mail = _conectar_imap(objetivo["imap_server"], objetivo["email_user"], objetivo["email_pass"])
        inicio = time.time()

        while time.time() - inicio < timeout_segundos:
            time.sleep(2)
            mail.noop()

            ids_actuales = _obtener_ids_existentes(mail, objetivo["otp_from"])
            ids_nuevos = sorted(list(ids_actuales - ids_previos), key=lambda x: int(x))

            if ids_nuevos:
                _, data = mail.fetch(ids_nuevos[-1], "(RFC822)")
                msg = email.message_from_bytes(data[0][1])

                texto_plano, texto_html = "", ""
                if msg.is_multipart():
                    for part in msg.walk():
                        tipo = part.get_content_type()
                        payload = part.get_payload(decode=True)
                        if not payload:
                            continue
                        contenido = payload.decode(errors="ignore")
                        if tipo == "text/plain":
                            texto_plano += contenido + " "
                        elif tipo == "text/html":
                            texto_html += contenido + " "
                else:
                    payload = msg.get_payload(decode=True)
                    if payload:
                        contenido = payload.decode(errors="ignore")
                        if msg.get_content_type() == "text/html":
                            texto_html = contenido
                        else:
                            texto_plano = contenido

                cuerpo_limpio = re.sub(r"\s+", " ", texto_plano).strip() if texto_plano.strip() else _limpiar_html(texto_html)

                matches_frase = re.findall(
                    r"(?:c[oó]digo|verificaci[oó]n|otp|clave)[^0-9]{0,30}(\d{6})",
                    cuerpo_limpio,
                    re.IGNORECASE
                )
                if matches_frase:
                    codigo = matches_frase[-1]
                else:
                    todos_codigos = re.findall(r"\b\d{6}\b", cuerpo_limpio)
                    codigo = todos_codigos[0] if todos_codigos else None

                if codigo:
                    print(f"[+] [{objetivo['nombre']}] OTP recibido correctamente.")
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
        print(f"[-] Error consultando IMAP: {e}")

    return None


# Ejecuta un intento rápido de inicio de sesión para una plataforma
def intentar_login_unico(objetivo: dict, numero_intento: int) -> tuple[bool, str]:
    nombre = objetivo["nombre"]

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        context.route("**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf}", lambda route: route.abort())
        page = context.new_page()

        try:
            print(f"[*] [{nombre} | Intento {numero_intento}] Cargando login...")
            try:
                page.goto(objetivo["url"], timeout=30000, wait_until="domcontentloaded")
                page.wait_for_selector('[id="loginForm:itCedula"]', timeout=20000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado al cargar la página de login.")

            page.fill('[id="loginForm:itCedula"]', objetivo["app_user"])
            page.fill('[id="loginForm:isPasswordLogin"]', objetivo["app_pass"])

            ids_previos = preparar_buzon_antes_de_otp(objetivo)

            page.click('[id="loginForm:cbIngresarLogin"]')
            try:
                page.wait_for_selector('[id="fAutenticacion:itCedula"]', timeout=20000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado esperando la pantalla de OTP.")

            codigo_otp = extraer_otp_correo(objetivo, ids_previos=ids_previos, timeout_segundos=50)
            if not codigo_otp:
                raise TimeoutError("No llegó un código OTP nuevo al buzón en 50s.")

            campo_otp = page.locator('[id="fAutenticacion:itCedula"]')
            campo_otp.click()
            campo_otp.fill(codigo_otp)
            campo_otp.press("Tab")

            try:
                with page.expect_response(lambda r: r.status in [200, 302], timeout=20000):
                    page.click('[id="fAutenticacion:btnConsumirCodigo"]')
            except PlaywrightTimeoutError:
                raise TimeoutError("El servidor no respondió tras enviar el código OTP.")

            try:
                page.wait_for_selector('[id="fAplicaciones:cbSalir"]', timeout=35000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado esperando la pantalla principal tras validar OTP.")

            print(f"[+] [{nombre} | Intento {numero_intento}] Login exitoso.")

            if objetivo.get("cerrar_sesion", True):
                page.click('[id="fAplicaciones:cbSalir"]')
                page.wait_for_timeout(1000)

            return True, "Inicio de sesión completado"

        except Exception as e:
            error_mensaje = str(e)
            print(f"[-] [{nombre} | Intento {numero_intento}] Fallo: {error_mensaje}")
            return False, error_mensaje

        finally:
            browser.close()


# Reintenta hasta 3 veces un ambiente y retorna (exito, detalle_mensaje)
def evaluar_plataforma_con_reintentos(objetivo: dict, max_intentos: int = 3, espera_entre_intentos: int = 4) -> tuple[bool, str]:
    nombre = objetivo["nombre"]
    ultimo_error = "Error desconocido"

    for intento in range(1, max_intentos + 1):
        print(f"\n--- [{nombre}] Intento {intento}/{max_intentos} ---")
        exitoso, detalle = intentar_login_unico(objetivo, intento)

        if exitoso:
            return True, f"{detalle} (Intento {intento}/{max_intentos})"

        ultimo_error = f"(Fallo tras {intento}/{max_intentos} intentos) {detalle}"
        if intento < max_intentos:
            time.sleep(espera_entre_intentos)

    return False, ultimo_error


# Ejecuta los 3 monitoreos: avisa en caídas/recuperaciones y en las ventanas de 6:30 AM y 2:30 PM
def ejecutar_suite_monitoreos():
    validar_configuracion()

    if es_dia_festivo_colombia():
        sys.exit(0)

    ahora = ahora_colombia()
    clave_ventana = obtener_clave_ventana_actual(ahora)

    estados_previos = cargar_estados_previos()
    estados_nuevos = dict(estados_previos)
    resultados = []

    for indice, objetivo in enumerate(MONITOREOS, start=1):
        nombre = objetivo["nombre"]
        print(f"\n================ [{indice}/{len(MONITOREOS)}] {nombre} ================")

        exito, detalle = evaluar_plataforma_con_reintentos(objetivo, max_intentos=3, espera_entre_intentos=4)
        resultados.append(exito)

        estado_actual = "UP" if exito else "DOWN"
        registro_previo = estados_previos.get(nombre)

        if isinstance(registro_previo, dict):
            estado_anterior = registro_previo.get("estado")
            ultima_ventana_ok = registro_previo.get("ultima_ventana_ok", "")
        else:
            estado_anterior = registro_previo
            ultima_ventana_ok = ""

        nueva_ventana_ok = ultima_ventana_ok

        if estado_actual == "DOWN":
            if estado_anterior != "DOWN":
                notificar_google_chat(objetivo, exitoso=False, detalle=detalle)
            else:
                print(f"[*] [{nombre}] Sigue DOWN. Alerta ya enviada previamente.")
        else:
            if estado_anterior == "DOWN":
                notificar_google_chat(objetivo, exitoso=True, detalle=f"Servicio restablecido - {detalle}")
                if clave_ventana:
                    nueva_ventana_ok = clave_ventana
            elif clave_ventana and ultima_ventana_ok != clave_ventana:
                notificar_google_chat(objetivo, exitoso=True, detalle=f"Reporte programado ({ahora.strftime('%I:%M %p')}) - {detalle}")
                nueva_ventana_ok = clave_ventana
            else:
                print(f"[*] [{nombre}] Operativo (UP). Sin novedad ni ventana de reporte.")

        estados_nuevos[nombre] = {
            "estado": estado_actual,
            "ultima_ventana_ok": nueva_ventana_ok
        }

    guardar_estados_actuales(estados_nuevos)

    if not all(resultados):
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    ejecutar_suite_monitoreos()