#!/usr/bin/env python3
"""Arranca Preferendum en LABORATORIO con los codigos de 2FA en un archivo.

POR QUE EXISTE
Para recorrer la interfaz completa -administracion incluida- hace falta pasar
el segundo factor, y una copia aislada no tiene -ni debe tener- credenciales
de correo: si las tuviera, una prueba podria escribirle a una persona real.
Esta herramienta resuelve eso sin tocar el producto.

POR QUE ES UNA HERRAMIENTA Y NO CODIGO DE main.py
Porque asi NO VIAJA EN EL DESPLIEGUE. main.py no contiene ni una linea de
esto: el parcheo ocurre aqui, en el proceso que tu lanzas a mano para probar.
Si este archivo no se ejecuta, el comportamiento de Preferendum es
exactamente el de produccion. No hay variable de entorno que pueda encender
nada en el servidor real, porque alli no existe este codigo.

SALVAGUARDAS
  1. Se niega a arrancar si DATABASE_URL no es sqlite. Produccion es
     PostgreSQL, de modo que esta herramienta no puede apuntarse alli ni por
     accidente ni a proposito sin reescribirla.
  2. Se niega a arrancar si detecta credenciales de correo en el entorno:
     con un canal real disponible, interceptar los codigos no tiene sentido y
     seria peligroso.
  3. Solo escucha en 127.0.0.1.

USO
    DATABASE_URL="sqlite:///./laboratorio.db" \
    ADMIN_SECRET=... JWT_SECRET=... \
    python tools/laboratorio_otp.py --archivo /tmp/codigos.txt

Los codigos aparecen en el archivo indicado, una linea por envio:
    2026-12-02T05:51:28.575408<TAB>correo@example.invalid<TAB>927626
"""
import argparse
import os
import sys
from datetime import datetime


def _abortar(motivo: str) -> None:
    print(f'[laboratorio] NO SE ARRANCA: {motivo}', file=sys.stderr)
    raise SystemExit(2)


def comprobar_salvaguardas() -> None:
    url = (os.getenv('DATABASE_URL', '') or '').strip().lower()
    if not url.startswith('sqlite'):
        _abortar(
            'DATABASE_URL no es sqlite. Esta herramienta intercepta los codigos '
            'de segundo factor y solo puede usarse contra una base desechable. '
            f'Recibido: {url.split("://")[0] or "(vacio)"}://...')
    reales = [v for v in ('GMAIL_USER', 'GMAIL_APP_PASSWORD', 'RESEND_API_KEY',
                          'TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN')
              if (os.getenv(v, '') or '').strip()]
    if reales:
        _abortar(
            f'hay credenciales de envio en el entorno ({", ".join(reales)}). '
            'Con un canal real disponible no se interceptan codigos: quitalas '
            'del entorno de pruebas.')


def instalar_desvio(archivo: str):
    """Sustituye el envio de correo de main por uno que escribe en disco.

    Se conserva el envio original y se le da la primera oportunidad: si algun
    dia el laboratorio tuviera un canal de verdad, se usaria ese. Solo cuando
    no sale se deja el codigo en el archivo.
    """
    import main

    original = main.send_email_otp

    def send_email_otp_laboratorio(email, code, name='', lang=''):
        try:
            if original(email, code, name, lang):
                return True
        except Exception:
            pass
        try:
            with open(archivo, 'a', encoding='utf-8') as f:
                f.write(f'{datetime.utcnow().isoformat()}\t{email}\t{code}\n')
            print(f'[laboratorio] codigo para {email} escrito en {archivo}')
            return True
        except Exception as e:
            print(f'[laboratorio] no se pudo escribir el codigo: {e}', file=sys.stderr)
            return False

    main.send_email_otp = send_email_otp_laboratorio
    return main


def main_cli() -> None:
    p = argparse.ArgumentParser(description='Preferendum en laboratorio, con los codigos en un archivo')
    p.add_argument('--archivo', default='/tmp/preferendum_codigos_laboratorio.txt',
                   help='donde dejar los codigos de segundo factor')
    p.add_argument('--puerto', type=int, default=8000)
    args = p.parse_args()

    comprobar_salvaguardas()
    modulo = instalar_desvio(args.archivo)

    print('[laboratorio] Preferendum con desvio de codigos ACTIVO')
    print(f'[laboratorio] base de datos : {os.getenv("DATABASE_URL")}')
    print(f'[laboratorio] codigos en    : {args.archivo}')
    print('[laboratorio] este desvio NO existe en main.py: no viaja en el despliegue')

    import uvicorn
    uvicorn.run(modulo.app, host='127.0.0.1', port=args.puerto, log_level='warning')


if __name__ == '__main__':
    main_cli()
