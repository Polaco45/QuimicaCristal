# -*- coding: utf-8 -*-
"""
Emisión de la factura C por el web service de facturación de ARCA (WSFEv1),
representando al monotributista.

Cómo funciona la representación: cada monotributista delega UNA vez, con su
clave fiscal, el servicio web «Facturación electrónica» (wsfe) a la CUIT del
representante (Sergio). Con el certificado del representante se pide el ticket
de acceso a WSAA y en cada pedido a WSFEv1 va como «Cuit» la CUIT del
monotributista. Es lo mismo que hacen los sistemas de facturación que emiten
por sus clientes.

ARCA no da un ticket nuevo mientras el anterior siga vigente (unas 12 horas):
por eso el ticket se guarda y se reusa (lo guarda el modelo de Odoo).

No importa Odoo: recibe el certificado y la clave en bytes. Usa pyafipws
(requirements.txt del repositorio: ingadhoc/pyafipws@odoo18).
"""
import os
import re
import tempfile
from datetime import datetime, timezone

WSAA_HOMO = 'https://wsaahomo.afip.gov.ar/ws/services/LoginCms?wsdl'
WSAA_PROD = 'https://wsaa.afip.gov.ar/ws/services/LoginCms?wsdl'
WSFE_HOMO = 'https://wswhomo.afip.gov.ar/wsfev1/service.asmx?WSDL'
WSFE_PROD = 'https://servicios1.afip.gov.ar/wsfev1/service.asmx?WSDL'

_RE_VENCE = re.compile(r'<expirationTime>([^<]+)</expirationTime>')


class WsfeError(Exception):
    """ARCA no dio el CAE o el ticket. El mensaje trae lo que contestó."""


def ticket_vigente(ticket_xml, ahora=None, margen_min=10):
    """True si el ticket de acceso todavía sirve (con 10 minutos de margen)."""
    encontrado = _RE_VENCE.search(ticket_xml or '')
    if not encontrado:
        return False
    try:
        vence = datetime.fromisoformat(encontrado.group(1).strip())
    except ValueError:
        return False
    if vence.tzinfo is None:
        vence = vence.replace(tzinfo=timezone.utc)
    ahora = ahora or datetime.now(timezone.utc)
    return (vence - ahora).total_seconds() > margen_min * 60


class SesionWsfe:
    """Una sesión con ARCA para emitir una o varias facturas C en la misma corrida."""

    def __init__(self, cert, clave, produccion, ticket=None):
        self.cert = cert
        self.clave = clave
        self.produccion = produccion
        self.ticket = ticket if ticket_vigente(ticket) else None
        self._carpeta = None
        self._wsfe = None

    def __enter__(self):
        self._carpeta = tempfile.TemporaryDirectory()
        return self

    def __exit__(self, *exc):
        if self._carpeta:
            self._carpeta.cleanup()
        return False

    def _autenticar(self):
        if self.ticket:
            return self.ticket
        from pyafipws.wsaa import WSAA  # import tardío: solo hace falta al emitir
        carpeta = self._carpeta.name
        ruta_cert = os.path.join(carpeta, 'cert.crt')
        ruta_clave = os.path.join(carpeta, 'clave.key')
        with open(ruta_cert, 'wb') as archivo:
            archivo.write(self.cert)
        with open(ruta_clave, 'wb') as archivo:
            archivo.write(self.clave)
        os.chmod(ruta_clave, 0o600)
        wsaa = WSAA()
        ticket = wsaa.Autenticar('wsfe', ruta_cert, ruta_clave,
                                 wsdl=WSAA_PROD if self.produccion else WSAA_HOMO,
                                 cache=carpeta)
        if not ticket:
            raise WsfeError("WSAA no dio el ticket: %s" % (wsaa.Excepcion or wsaa.Traceback))
        self.ticket = ticket
        return ticket

    def _cliente(self):
        if self._wsfe is None:
            from pyafipws.wsfev1 import WSFEv1
            wsfe = WSFEv1()
            wsfe.LanzarExcepciones = True
            wsfe.HOMO = not self.produccion
            wsfe.Conectar(self._carpeta.name, WSFE_PROD if self.produccion else WSFE_HOMO)
            wsfe.SetTicketAcceso(self._autenticar())
            self._wsfe = wsfe
        return self._wsfe

    def emitir_factura_c(self, cuit_emisor, punto_venta, armar):
        """Pide el CAE de una factura C. Devuelve {'numero', 'cae', 'cae_vto', 'obs'}.

        armar(numero) → dict con los parámetros de CrearFactura
        (sueldos_reglas.armar_factura_c): el número sale del último autorizado
        en ARCA en ese momento.
        """
        wsfe = self._cliente()
        wsfe.Cuit = cuit_emisor
        ultimo = wsfe.CompUltimoAutorizado(11, int(punto_venta))
        numero = int(ultimo or 0) + 1
        wsfe.CrearFactura(**armar(numero))
        wsfe.CAESolicitar()
        if wsfe.Resultado != 'A' or not wsfe.CAE:
            raise WsfeError("ARCA rechazó la factura (resultado %s): %s %s" % (
                wsfe.Resultado, wsfe.ErrMsg or '', wsfe.Obs or ''))
        return {
            'numero': numero,
            'cae': wsfe.CAE,
            'cae_vto': wsfe.Vencimiento,  # AAAAMMDD
            'obs': wsfe.Obs or '',
        }
