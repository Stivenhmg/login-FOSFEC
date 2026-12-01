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

# Webhooks de Google Chat (General y opcionales por ambiente)
GOOGLE_CHAT_WEBHOOK_DEFAULT = os.getenv("GOOGLE_CHAT_WEBHOOK") or "https://chat.googleapis.com/v1/spaces/AAQA32cRTYY/messages?key=AIzaSyDdI0hCZtE6vySjMm-WEfRq3CPzqKqqsHI&token=EeyVrPi97bg-sJiwwMF6p41XlC8w5BkUAUEiM2TUYxo"

# Configuración ordenada de los 4 monitoreos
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
    {
        "nombre": "Zenith Pruebas",
        "url": os.getenv("URL_PRUEBAS") or "https://zenithpruebas.asopagos.com/ASOPAGOSV3/faces/jsp/login.jsp",
        "app_user": os.getenv("USER_PRUEBAS") or "stiven.martinez",
        "app_pass": os.getenv("PASS_PRUEBAS") or "ZSti43$Her%$",
        "imap_server": "imap.gmail.com",
        "email_user": os.getenv("EMAIL_PRUEBAS") or "stiven.martinez@asopagos.com",
        "email_pass": os.getenv("EMAIL_PASS_PRUEBAS") or "kfwsxulyolkllkso",
        "otp_from": "prestacionfosfec.com",
        "webhook": os.getenv("WEBHOOK_PRUEBAS") or GOOGLE_CHAT_WEBHOOK_DEFAULT,
        "cerrar_sesion": False,
    },
]


# Envía una tarjeta estructurada (Cards v2) al espacio de Google Chat
def notificar_google_chat(
    webhook_url: str,
    nombre_plataforma: str,
    exitoso: bool,
    detalle: str,
    url_plataforma: str = ""
):
    if not webhook_url or "PEGA_AQUI" in webhook_url:
        print(f"[!] Webhook no configurado para '{nombre_plataforma}'. Omitiendo notificación.")
        return

    tz_colombia = timezone(timedelta(hours=-5))
    hora_actual = datetime.now(tz_colombia).strftime("%Y-%m-%d %I:%M:%S %p")

    if exitoso:
        estado_badge = '<font color="#188038"><b>OPERATIVO</b></font>'
        icono_cabecera = "https://fonts.gstatic.com/s/i/short-term/release/googlesymbols/verified_user/default/48px.svg"
        subtitulo = "Monitoreo Sintético • Acceso y OTP verificados"
        icono_detalle = "DESCRIPTION"
    else:
        estado_badge = '<font color="#d93025"><b>FALLO CRÍTICO</b></font>'
        icono_cabecera = "https://fonts.gstatic.com/s/i/short-term/release/googlesymbols/gpp_bad/default/48px.svg"
        subtitulo = "Alerta de Disponibilidad • Requiere revisión"
        icono_detalle = "TICKET"

    widgets = [
        {
            "columns": {
                "columnItems": [
                    {
                        "horizontalSizeStyle": "FILL_AVAILABLE_SPACE",
                        "horizontalAlignment": "START",
                        "verticalAlignment": "CENTER",
                        "widgets": [
                            {
                                "decoratedText": {
                                    "topLabel": "ESTADO DEL SERVICIO",
                                    "text": estado_badge,
                                    "startIcon": {"knownIcon": "STAR" if exitoso else "INVITE"}
                                }
                            }
                        ]
                    },
                    {
                        "horizontalSizeStyle": "FILL_AVAILABLE_SPACE",
                        "horizontalAlignment": "START",
                        "verticalAlignment": "CENTER",
                        "widgets": [
                            {
                                "decoratedText": {
                                    "topLabel": "FECHA Y HORA (COT)",
                                    "text": hora_actual,
                                    "startIcon": {"knownIcon": "CLOCK"}
                                }
                            }
                        ]
                    }
                ]
            }
        },
        {"divider": {}},
        {
            "decoratedText": {
                "topLabel": "DIAGNÓSTICO DE EJECUCIÓN",
                "text": detalle,
                "wrapText": True,
                "startIcon": {"knownIcon": icono_detalle}
            }
        }
    ]

    if url_plataforma:
        widgets.append({
            "buttonList": {
                "buttons": [
                    {
                        "text": f"Login en {nombre_plataforma}",
                        "icon": {"knownIcon": "OPEN_IN_NEW"},
                        "onClick": {
                            "openLink": {"url": url_plataforma}
                        }
                    }
                ]
            }
        })

    payload_dict = {
        "text": f"[{'OK' if exitoso else 'ALERTA'}] {nombre_plataforma}: {detalle}",
        "cardsV2": [
            {
                "cardId": f"monitoreo-{int(time.time() * 1000)}",
                "card": {
                    "header": {
                        "title": nombre_plataforma,
                        "subtitle": subtitulo,
                        "imageUrl": icono_cabecera,
                        "imageType": "CIRCLE"
                    },
                    "sections": [
                        {
                            "widgets": widgets
                        }
                    ]
                }
            }
        ]
    }

    payload = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json; charset=UTF-8"}
    )

    for intento in range(1, 4):
        try:
            print(f"[*] Enviando tarjeta de '{nombre_plataforma}' a Google Chat (Intento {intento}/3)...")
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status == 200:
                    print(f"[+] Tarjeta de '{nombre_plataforma}' enviada con éxito.")
                    return
        except Exception as e:
            print(f"[-] Intento {intento} fallido al notificar ({e}).")
            if intento < 3:
                time.sleep(2)


# Valida si en la fecha actual de Colombia (UTC-5) es día festivo nacional
def es_dia_festivo_colombia() -> bool:
    tz_colombia = timezone(timedelta(hours=-5))
    hoy_colombia = datetime.now(tz_colombia).date()
    festivos_colombia = holidays.country_holidays("CO")

    if hoy_colombia in festivos_colombia:
        nombre_festivo = festivos_colombia.get(hoy_colombia)
        print(f"[*] Hoy ({hoy_colombia}) es festivo en Colombia: '{nombre_festivo}'. Omitiendo ejecución.")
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


# Devuelve el conjunto de IDs actuales del remitente en Gmail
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
            print(f"[*] [{objetivo['nombre']}] Limpiando {len(ids_viejos)} correo(s) OTP anterior(es)...")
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
        print(f"[!] Advertencia al preparar buzón ({objetivo['email_user']}): {e}")

    return ids_restantes


# Quita estilos CSS y etiquetas HTML para evitar falsos códigos numéricos
def _limpiar_html(texto_html: str) -> str:
    texto = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", texto_html, flags=re.DOTALL | re.IGNORECASE)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = html.unescape(texto)
    return re.sub(r"\s+", " ", texto).strip()


# Espera estrictamente un correo NUEVO (ID no presente en ids_previos) y extrae el OTP
def extraer_otp_correo(objetivo: dict, ids_previos: set, timeout_segundos: int = 60):
    print(f"[*] [{objetivo['nombre']}] Esperando nuevo correo OTP en {objetivo['email_user']}...")
    try:
        mail = _conectar_imap(objetivo["imap_server"], objetivo["email_user"], objetivo["email_pass"])
        inicio = time.time()

        while time.time() - inicio < timeout_segundos:
            time.sleep(3)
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
                    print(f"[+] [{objetivo['nombre']}] Nuevo código OTP detectado: {codigo}")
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


# Ejecuta un intento completo de inicio de sesión para una plataforma
def intentar_login_unico(objetivo: dict, numero_intento: int) -> tuple[bool, str]:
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
            # 1. Cargar página y diligenciar credenciales
            print(f"[*] [{nombre} | Intento {numero_intento}] Abriendo página de login...")
            try:
                page.goto(objetivo["url"], timeout=35000, wait_until="networkidle")
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado al cargar la página de login (35s).")

            page.fill('[id="loginForm:itCedula"]', objetivo["app_user"])
            page.fill('[id="loginForm:isPasswordLogin"]', objetivo["app_pass"])

            # 2. Preparar buzón antes de solicitar el nuevo OTP
            ids_previos = preparar_buzon_antes_de_otp(objetivo)

            # 3. Enviar formulario y esperar pantalla de OTP
            print(f"[*] [{nombre} | Intento {numero_intento}] Enviando formulario inicial...")
            page.click('[id="loginForm:cbIngresarLogin"]')

            try:
                page.wait_for_selector('[id="fAutenticacion:itCedula"]', timeout=25000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado esperando la pantalla de solicitud de OTP (25s).")

            # 4. Obtener nuevo OTP desde Gmail
            codigo_otp = extraer_otp_correo(objetivo, ids_previos=ids_previos, timeout_segundos=60)
            if not codigo_otp:
                raise TimeoutError(f"No llegó un código OTP nuevo a {objetivo['email_user']} dentro de los 60s.")

            # 5. Ingresar OTP y validar
            print(f"[*] [{nombre} | Intento {numero_intento}] Ingresando y validando OTP...")
            campo_otp = page.locator('[id="fAutenticacion:itCedula"]')
            campo_otp.click()
            campo_otp.fill("")
            campo_otp.press_sequentially(codigo_otp, delay=80)

            try:
                with page.expect_response(lambda r: r.status in [200, 302], timeout=20000):
                    page.click('[id="fAutenticacion:btnConsumirCodigo"]')
            except PlaywrightTimeoutError:
                raise TimeoutError("El servidor no respondió tras enviar el código OTP (20s).")

            # 6. Confirmar acceso verificando presencia del botón Salir
            print(f"[*] [{nombre} | Intento {numero_intento}] Confirmando ingreso...")
            try:
                page.wait_for_selector('[id="fAplicaciones:cbSalir"]', timeout=45000)
            except PlaywrightTimeoutError:
                raise TimeoutError("Tiempo de espera agotado esperando la pantalla principal tras validar OTP (45s).")

            print(f"[+] [{nombre} | Intento {numero_intento}] Inicio de sesión completado con éxito.")

            # 7. Cerrar sesión si aplica para este ambiente
            if objetivo.get("cerrar_sesion", True):
                page.click('[id="fAplicaciones:cbSalir"]')
                page.wait_for_timeout(1500)

            return True, "Inicio de sesión completado de forma exitosa.."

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


# Reintenta hasta 3 veces un ambiente y envía su tarjeta independiente a Google Chat
def evaluar_plataforma_con_reintentos(objetivo: dict, max_intentos: int = 3, espera_entre_intentos: int = 8) -> bool:
    nombre = objetivo["nombre"]
    ultimo_error = "Error desconocido"

    for intento in range(1, max_intentos + 1):
        print(f"\n--- [{nombre}] Intento {intento} de {max_intentos} ---")
        exitoso, detalle = intentar_login_unico(objetivo, intento)

        if exitoso:
            msg_exito = f"{detalle}."
            notificar_google_chat(
                objetivo["webhook"],
                nombre,
                exitoso=True,
                detalle=msg_exito,
                url_plataforma=objetivo["url"]
            )
            return True

        ultimo_error = f"Fallo engreso: {detalle}"

        if intento < max_intentos:
            print(f"[*] Esperando {espera_entre_intentos}s antes de reintentar '{nombre}'...")
            time.sleep(espera_entre_intentos)

    notificar_google_chat(
        objetivo["webhook"],
        nombre,
        exitoso=False,
        detalle=ultimo_error,
        url_plataforma=objetivo["url"]
    )
    return False


# Orquesta la ejecución secuencial de todos los monitoreos configurados
def ejecutar_suite_monitoreos():
    if es_dia_festivo_colombia():
        sys.exit(0)

    resultados = []

    for indice, objetivo in enumerate(MONITOREOS, start=1):
        print("\n========================================================")
        print(f" MONITOREO {indice}/{len(MONITOREOS)}: {objetivo['nombre']}")
        print("========================================================")

        exito = evaluar_plataforma_con_reintentos(objetivo, max_intentos=3, espera_entre_intentos=8)
        resultados.append(exito)

        if indice < len(MONITOREOS):
            time.sleep(4)

    if not all(resultados):
        print("\n[!] Finalizado: uno o más monitoreos reportaron fallo.")
        sys.exit(1)

    print("\n[+] Finalizado: todos los monitoreos respondieron exitosamente.")
    sys.exit(0)


if __name__ == "__main__":
    ejecutar_suite_monitoreos()