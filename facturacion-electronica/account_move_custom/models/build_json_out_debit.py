# build_json_out_debit.py

from odoo.exceptions import ValidationError
from .api_utils import build_common_headers
from .utils_invoice import get_id_doc, get_emisor, get_comprador, get_items, get_exchange_rate
from odoo.fields import Date as fields_date

def build_json_out_debit(invoice, ambiente):
    invoice.ensure_one()

    if invoice.out_invoice_ecf_type != '33':
        raise ValidationError("Este método solo aplica para notas de débito (Tipo e-CF 33)")

    if not invoice.out_invoice_income_type:
        raise ValidationError("El campo 'Tipo de ingreso' es requerido")

    if not invoice.out_invoice_payment_type:
        raise ValidationError("El campo 'Tipo de Pago' es requerido")

    if not invoice.out_invoice_e_ncf:
        raise ValidationError("No se encontró el NCF modificado para la nota de débito.")

    if not invoice.out_invoice_digital_signature_date:
        raise ValidationError("La fecha de firma del NCF modificado no está disponible.")

    ecf_encabezado = {
        'IdDoc': get_id_doc(invoice),
        'Emisor': get_emisor(invoice),
        'Comprador': get_comprador(invoice)
    }

    # Otra moneda
    if invoice.currency_id and invoice.currency_id.name.upper() != 'DOP':
        tipo_cambio = get_exchange_rate(
            invoice.currency_id,
            invoice.company_id,
            invoice.invoice_date or fields_date.today()
        )
        ecf_encabezado['OtraMoneda'] = {
            'TipoMoneda': invoice.currency_id.name.upper(),
            'MontoTotalOtraMoneda': f"{invoice.amount_total:.2f}",
            'TipoCambio': f"{tipo_cambio:.2f}"
        }

    body = {
        'ECFEncabezado': ecf_encabezado,
        'DetallesItems': {
            'Item': get_items(invoice.invoice_line_ids)
        },
        'InformacionReferencia': {
            'ncfModificado': invoice.out_invoice_e_ncf,
            'fechaNCFModificado': invoice.out_invoice_digital_signature_date.strftime('%d-%m-%Y'),
            'FechaHoraFirma': invoice.out_invoice_digital_signature_date.strftime('%Y-%m-%dT%H:%M:%S'),
            'codigoModificacion': '3',
            'razonModificacion': invoice.ref.split(', ')[1] if invoice.ref and ', ' in invoice.ref else 'Razón no especificada'
        },
        'DatosAdicionales': {
            "CorreoResponsable": invoice.company_id.email or "",
            "SecuencialERP": invoice.name,
            "UsuarioTransaccionERP": invoice.user_id.name or "",
            "IP": "127.0.0.1",
            "NombreIntegracion": "Odoo v17"
        }
    }

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    params = {'Ambiente': ambiente}
    headers = build_common_headers()

    return url, headers, params, body
