from odoo.exceptions import ValidationError
from odoo.fields import Date as fields_date
import logging
from datetime import date

_logger = logging.getLogger(__name__)

def get_emisor(invoice):
    company = invoice.company_id

    if not company.vat:
        _logger.warning("La empresa no tiene RNC (vat) configurado.")

    return {
        'RNCEmisor': str(company.vat or ''),
        'FechaEmision': invoice.invoice_date.strftime('%Y-%m-%d') if invoice.invoice_date else ''
    }

def get_comprador(invoice):
    partner = invoice.partner_id

    if not partner.vat:
        _logger.warning("El proveedor no tiene RNC o Cédula configurado.")
    
    return {
        'RNCComprador': str(partner.vat or ''),
        'RazonSocialComprador': str(partner.name or '')
    }


def get_exchange_rate(currency, company, invoice_date):
    if not currency or currency.name.upper() == 'DOP':
        return 1.0

    date_used = invoice_date or fields_date.today()
    _logger.info(f"Buscando tasa para moneda {currency.name}, compañía {company.name}, fecha {date_used}")

    rate_candidates = currency.rate_ids.filtered(lambda r: r.company_id == company and r.name <= date_used)

    if not rate_candidates:
        raise ValidationError(f"No se encontró tasa de cambio válida para la moneda {currency.name} "
                              f"en la fecha {date_used} para la compañía {company.name}.")

    latest_rate = rate_candidates.sorted(key=lambda r: r.name, reverse=True)[0]

    if not latest_rate.company_rate:
        raise ValidationError(f"La tasa de cambio encontrada ({latest_rate.name}) no tiene 'company_rate' válido.")

    tipo_cambio = round(1 / latest_rate.company_rate, 2)
    _logger.info(f"Tasa encontrada: {tipo_cambio} basada en company_rate {latest_rate.company_rate} del {latest_rate.name}")
    return tipo_cambio

def get_items(invoice_line_ids):
    def is_itbis(tax):
        gname = (tax.tax_group_id.name or '').upper()
        gcode = (getattr(tax.tax_group_id, 'l10n_do_code', '') or '').upper()
        tname = (tax.name or '').upper()
        return ('ITBIS' in gname) or ('ITBIS' in gcode) or ('ITBIS' in tname)

    def is_isr(tax):
        gname = (tax.tax_group_id.name or '').upper()
        gcode = (getattr(tax.tax_group_id, 'l10n_do_code', '') or '').upper()
        tname = (tax.name or '').upper()
        return ('ISR' in gname) or ('RENTA' in gname) or ('ISR' in gcode) or ('RENTA' in tname)

    def detect_invoice_indicator_from_positive_itbis(taxes_res, tipo_ecf, env):
        """Devuelve '1','2','3','4' según ITBIS positivo. Para 43 fuerza '4'."""
        if tipo_ecf == '43':
            return '4'  # Gasto menor = Exento según tu regla

        indicator = None
        # Buscar ITBIS >= 0 en la lista computada
        for t in taxes_res.get('taxes', []):
            amt = t.get('amount', 0.0)
            if amt < 0:
                continue
            tax = line.env['account.tax'].browse(t['id'])
            if is_itbis(tax):
                # Determinar 18/16/0 por porcentaje configurado en el impuesto
                # NOTA: usamos tax.amount porque es la tasa configurada,
                # no el monto aplicado.
                rate = float(getattr(tax, 'amount', 0.0) or 0.0)
                if abs(rate - 18.0) < 0.001:
                    indicator = '1'
                    break
                elif abs(rate - 16.0) < 0.001:
                    indicator = '2'
                elif abs(rate - 0.0) < 0.001:
                    indicator = '4'
        # Si no se encontró ITBIS positivo, o es exento por definición:
        return indicator or '4'

    items = []
    line_number = 1

    for line in invoice_line_ids:
        if line.display_type in ('line_section', 'line_note'):
            continue
        if not line.product_id:
            _logger.warning(f"Línea sin producto: {line.name}")
            continue
        if not line.tax_ids:
            raise ValidationError(f"La línea '{line.name}' no tiene impuesto configurado.")
        if not line.price_unit:
            raise ValidationError(f"La línea '{line.name}' tiene precio unitario igual a cero.")
        if not line.quantity:
            raise ValidationError(f"La línea '{line.name}' tiene cantidad igual a cero.")

        move = line.move_id
        tipo_ecf = move.purchase_invoice_ecf_type or move.out_invoice_ecf_type

        # --- Moneda / TC
        es_moneda_extranjera = (move.currency_id.name or '').upper() != 'DOP'
        if es_moneda_extranjera:
            tipo_cambio = get_exchange_rate(
                move.currency_id, move.company_id, move.invoice_date or fields_date.today()
            )
        else:
            tipo_cambio = 1.0

        # --- Precios / descuentos
        qty = float(line.quantity)
        price_unit = float(line.price_unit)
        disc = float(line.discount or 0.0)

        price_unit_net = round(price_unit * (1 - disc / 100.0), 6)
        bruto_moneda = round(price_unit * qty, 2)
        descuento_moneda = round(bruto_moneda * (disc / 100.0), 2) if disc else 0.0
        neto_moneda = round(bruto_moneda - descuento_moneda, 2)

        precio_dop = round(price_unit_net * tipo_cambio, 2)  # unitario neto DOP
        neto_dop = round(neto_moneda * tipo_cambio, 2)

        # --- Calcular todos los impuestos aplicados a la línea
        taxes_res = line.tax_ids.compute_all(
            price_unit=price_unit_net,
            currency=line.currency_id,
            quantity=qty,
            product=line.product_id,
            partner=move.partner_id,
        )

        # --- Determinar IndicadorFacturacion (solo ITBIS positivo)
        invoice_indicator = detect_invoice_indicator_from_positive_itbis(taxes_res, tipo_ecf, line.env)

        # --- Acumular retenciones por línea (varias retenciones soportadas)
        itbis_ret_line = 0.0
        isr_ret_line = 0.0

        for t in taxes_res.get('taxes', []):
            amount_applied = float(t.get('amount', 0.0))
            tax = line.env['account.tax'].browse(t['id'])

            # Heurística para retenciones:
            #  (a) monto aplicado negativo, o
            #  (b) el nombre configurado del impuesto empieza con '-'
            name_starts_minus = (tax.name or '').strip().startswith('-')
            is_retention = (amount_applied < 0) or name_starts_minus

            if not is_retention:
                continue

            if is_itbis(tax):
                itbis_ret_line += abs(amount_applied)
            elif is_isr(tax):
                isr_ret_line += abs(amount_applied)
            else:
                # Si cayese otro tipo, lo ignoramos o podrías mapear más tipos aquí.
                _logger.debug("Retención no clasificada (grupo desconocido): %s", tax.name)

        itbis_ret_dop = round(itbis_ret_line * tipo_cambio, 2)
        isr_ret_dop = round(isr_ret_line * tipo_cambio, 2)

        # --- Construir item
        item_data = {
            'NumeroLinea': str(line_number),
            'IndicadorFacturacion': invoice_indicator,
            'IndicadorBienoServicio': '2' if line.product_id.type == 'service' else '1',
            'CantidadItem': f"{qty:.2f}",
            'UnidadMedida': str(getattr(line.product_uom_id, 'x_studio_codigo_dgii', None) or '43'),
            'PrecioUnitarioItem': f"{precio_dop:.2f}",
            'MontoItem': f"{neto_dop:.2f}",
            'NombreItem': line.product_id.name or line.name or "Item",
        }

        # Descuento (si existe)
        if descuento_moneda > 0:
            descuento_dop = round(descuento_moneda * tipo_cambio, 2)
            item_data['descuentoMonto'] = f"{descuento_dop:.2f}"
            item_data['tablaSubDescuento'] = {
                'subDescuento': [{
                    'tipoSubDescuento': '%',
                    'SubDescuentoPorcentaje': f"{disc:.2f}",
                    'montoSubDescuento': f"{descuento_dop:.2f}",
                }]
            }

        # OtraMonedaDetalle
        if es_moneda_extranjera:
            item_data['OtraMonedaDetalle'] = {
                'PrecioOtraMoneda': f"{price_unit_net:.2f}",
                'DescuentoOtraMoneda': f"{descuento_moneda:.2f}",
                'MontoItemOtraMoneda': f"{neto_moneda:.2f}",
                'TipoMoneda': (move.currency_id.name or '').upper(),
            }

        # Retención por línea: solo si hay algo retenido
        if itbis_ret_dop > 0 or isr_ret_dop > 0:
            indicador_agente = str(move.expense_retention_perception_indicator or '1')  # 1=Retención, 2=Percepción
            item_data['retencion'] = {
                "indicadorAgenteRetencionoPercepcion": indicador_agente,
                "montoITBISRetenido": f"{itbis_ret_dop:.2f}",
                "montoISRRetenido": f"{isr_ret_dop:.2f}",
            }

        items.append(item_data)
        line_number += 1

    if not items:
        raise ValidationError("No se generaron ítems válidos para la factura.")

    return items


def get_id_doc(move):
    if move.move_type == 'out_refund':
        tipo_ecf = '34'
    elif move.move_type == 'in_invoice':
        tipo_ecf = move.purchase_invoice_ecf_type
    else:
        tipo_ecf = move.out_invoice_ecf_type

    if not tipo_ecf:
        raise ValidationError("❌ El campo 'Tipo de ECF' no está definido para esta factura.")

    # Determinar IndicadorNotaCredito para notas de crédito
    indicador_nota_credito = None
    if move.move_type == "out_refund":
        # Buscar la factura original (reversed_entry_id)
        if move.reversed_entry_id and move.reversed_entry_id.invoice_date:
            fecha_factura_original = move.reversed_entry_id.invoice_date
            fecha_nota_credito = move.invoice_date or fields_date.today()
            
            # Calcular diferencia en días
            diferencia_dias = (fecha_nota_credito - fecha_factura_original).days
            
            # Según DGII: 0 si <= 30 días, 1 si > 30 días
            indicador_nota_credito = "0" if diferencia_dias <= 30 else "1"
            
            _logger.info(f"Nota de crédito {move.name}: Factura original {move.reversed_entry_id.name} "
                        f"emitida el {fecha_factura_original}, NC emitida el {fecha_nota_credito}. "
                        f"Diferencia: {diferencia_dias} días. IndicadorNotaCredito: {indicador_nota_credito}")
        else:
            # Si no hay factura original o no tiene fecha, usar valor por defecto
            _logger.warning(f"Nota de crédito {move.name} sin factura original vinculada o sin fecha. "
                          f"Usando IndicadorNotaCredito = '0' por defecto.")
            indicador_nota_credito = "0"

    # Construir documento base SIN TipoIngresos en la inicialización
    doc = {
        "TipoeCF": str(tipo_ecf),
        "IndicadorMontoGravado": "1",
        "TipoPago": "1" if move.move_type == "out_refund" else (
            move.out_invoice_payment_type if move.move_type == "out_invoice"
            else (move.purchase_order_payment_type or "1")
        )
    }
    
    # Agregar IndicadorNotaCredito SOLO para notas de crédito
    if indicador_nota_credito is not None:
        doc["IndicadorNotaCredito"] = indicador_nota_credito

    # AÑADIR TipoIngresos SOLO para facturas de VENTA
    if move.move_type == 'out_invoice' and tipo_ecf in ['31', '32', '33', '34', '44', '45', '46']:
        doc["TipoIngresos"] = move.out_invoice_income_type or "01"

    if move.move_type == 'out_refund':
        doc["TipoIngresos"] = "01"

    # Campos adicionales para ciertos tipos de facturas de venta (incluye '44' Régimen Especial)
    if move.move_type == 'out_invoice' and tipo_ecf in ['31', '32', '44', '45']:
        if move.invoice_date_due:
            doc["FechaLimitePago"] = move.invoice_date_due.strftime("%d-%m-%Y")
        doc["TablaFormasPago"] = {
            "FormaDePago": {
                "FormaPago": "4",
                "MontoPago": f"{move.amount_residual:.2f}"
            }
        }

    return doc
