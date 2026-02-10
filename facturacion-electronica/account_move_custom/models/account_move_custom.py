# -*- codigo2 -*-
import json
import requests
import logging
import re
from datetime import datetime
from odoo import models, fields, api
from odoo.exceptions import ValidationError

from .build_json_out_invoice import build_json_out_invoice
from .build_json_out_debit import build_json_out_debit
from .build_json_refund import build_json_refund
from .build_json_regimen_especial import build_json_regimen_especial
from .build_json_gubernamental import build_json_gubernamental
from .build_json_exportacion import build_json_exportacion
from .build_json_pago_exterior import build_json_pago_exterior
from .build_json_purchase_invoice import build_json_purchase_invoice
from .api_utils import handle_api_response, log_request

_logger = logging.getLogger(__name__)


# ====== EXTENSIÓN JOURNAL: flag propio tolerante a localización ======
class AccountJournal(models.Model):
    _inherit = 'account.journal'

    x_is_fiscal_journal = fields.Boolean(
        string='Diario Fiscal (DO)',
        help='Marcar si este diario se usa para documentos fiscales electrónicos (RD).',
        default=False,
    )


class AccountMoveCustom(models.Model):
    _inherit = 'account.move'

    # ===== Campos de E-CF (ventas) =====
    out_invoice_e_ncf = fields.Char(string='E-NCF', readonly=True)
    out_invoice_security_code = fields.Char(string='Código Seguridad', readonly=True)
    out_invoice_digital_signature_date = fields.Datetime(string='Fecha Firma Digital', readonly=True)
    out_invoice_fiscal_qr = fields.Binary(string='QR FISCAL', readonly=True)

    # ===== Indicadores/Gasto =====
    expense_billable_indicator = fields.Selection(
        [('0', 'No facturable'), ('1', 'Facturable')],
        string="Indicador de Facturación (Gasto)",
        default='1',
    )
    expense_retention_perception_indicator = fields.Selection(
        [('1', 'Retención'), ('2', 'Percepción')],
        string='Indicador de Retención/Percepción (Gasto)',
        default='1',
    )

    # Totales visibles (opcional)
    expense_itbis_retained = fields.Float("Monto ITBIS Retenido")
    expense_isr_retained = fields.Float("Monto ISR Retenido")

    # ===== Tipos/Parámetros ECF (ventas) =====
    out_invoice_ecf_type = fields.Selection([
        ('31', 'Factura de Crédito Fiscal Electrónico'),
        ('32', 'Factura de Consumo Electrónica'),
        ('33', 'Nota de Débito Electrónica'),
        ('34', 'Nota de Crédito Electrónica'),
        ('44', 'Regímenes Especiales Electrónico'),
        ('45', 'Gubernamental Electrónico'),
        ('46', 'Comprobante de Exportaciones Electrónico'),
    ], default='32', string='Tipo de ECF')

    out_invoice_income_type = fields.Selection([
        ('01', 'Ingresos por operaciones (No financieros)'),
        ('02', 'Ingresos Financieros'),
        ('03', 'Ingresos Extraordinarios'),
        ('04', 'Ingresos por Arrendamientos'),
        ('05', 'Ingresos por Venta de Activo Depreciable'),
        ('06', 'Otros Ingresos')
    ], default='01', string='Tipo de ingreso')

    out_invoice_payment_type = fields.Selection([
        ('1', 'Contado'),
        ('2', 'Crédito'),
        ('3', 'Gratuito')
    ], default='2', string='Tipo de pago')

    # ===== Notas de crédito (ventas) =====
    out_refund_modification_code = fields.Selection([
        ('1', 'Anula el NCF modificado'),
        ('2', 'Corrige Texto del Comprobante Fiscal modificado'),
        ('3', 'Corrige montos del NCF modificado'),
        ('4', 'Reemplazo NCF emitido en contingencia'),
        ('5', 'Referencia Factura Consumo Electrónica')
    ], default='3', string='Código de Modificación')

    out_refund_e_ncf = fields.Char(string='E-NCF', readonly=True)
    out_refund_security_code = fields.Char(string='Código Seguridad', readonly=True)
    out_refund_digital_signature_date = fields.Datetime(string='Fecha Firma Digital', readonly=True)
    out_refund_qr = fields.Binary(string='QR Nota de Crédito', readonly=True)

    # ===== Compras/Gastos =====
    purchase_invoice_ecf_type = fields.Selection([
        ('0', 'Factura de Compras Fiscal'),
        ('41', 'Factura Proveedor Informal Electronico'),
        ('43', 'Gasto Menor Electronico'),
        ('47', 'Pago al Exterior Electronico')
    ], string='Tipo de ECF (Compra)')

    expense_ecf_type = fields.Selection([
        ('43', 'Gasto Menor'),
        ('44', 'Régimen Especial'),
        ('45', 'Gubernamental')
    ], string='Tipo de ECF (Gasto)')

    expense_e_ncf = fields.Char(string='NCF Autorizado (Gasto)')
    expense_security_code = fields.Char(string='Código de Seguridad (Gasto)')
    expense_digital_signature_date = fields.Datetime(string='Fecha Firma Digital (Gasto)')
    expense_fiscal_qr = fields.Binary(string='QR Fiscal (Gasto)')

    # ===== Orden de Compra (si la vista lo usa) =====
    purchase_order_ecf_type = fields.Selection([
        ('41', 'Factura Proveedor'),
        ('44', 'Régimen Especial')
    ], string='Tipo de ECF (Orden de Compra)')

    purchase_order_payment_type = fields.Selection([
        ('01', 'Efectivo'),
        ('02', 'Cheque'),
        ('03', 'Transferencia'),
        ('04', 'Tarjeta'),
        ('05', 'Otros')
    ], string='Forma de Pago (Orden de Compra)')

    purchase_order_retention_perception_indicator = fields.Selection(
        [('1', 'Retención'), ('2', 'Percepción')],
        string='Indicador de Retención/Percepción (OC)',
        default='1',
    )

    purchase_order_e_ncf = fields.Char(string='NCF Autorizado (Orden de Compra)')
    purchase_order_security_code = fields.Char(string='Código de Seguridad (Orden de Compra)')
    purchase_order_digital_signature_date = fields.Datetime(string='Fecha Firma Digital (Orden de Compra)')
    purchase_order_fiscal_qr = fields.Binary(string='QR Fiscal (Orden de Compra)')

    # ===== Tasa de cambio =====
    currency_rate = fields.Float(
        string='Tasa de Cambio',
        compute='_compute_currency_rate',
        store=True,
        help='Tasa de conversión desde la moneda de la compañía a la moneda de la factura.'
    )

    # ---------- Helpers de tipo de cambio (defensivos) ----------
    def _get_rate_or_previous(self, currency, company, date):
        """
        Devuelve la tasa para 'currency' en 'company' a 'date'.
        - Si la moneda es la de la compañía o viene vacía, devuelve 1.0 (no consulta tasas).
        - Si no hay tasa exacta, usa la última <= date.
        """
        # Normalización
        if not currency:
            return 1.0
        company_curr = company.currency_id
        if currency == company_curr:
            return 1.0

        d = fields.Date.to_date(date) if date else fields.Date.context_today(self)

        # Intento normal (API de Odoo)
        rate = currency._get_rates(company, d).get(currency.id)
        if rate:
            return rate

        # Última tasa anterior
        rc = self.env['res.currency.rate'].search([
            ('currency_id', '=', currency.id),
            ('company_id', 'in', [company.id, False]),
            ('name', '<=', d),
        ], order='name desc', limit=1)
        if rc:
            _logger.warning("💱 Usando última tasa disponible %s para %s (fecha tasa=%s) al %s",
                            rc.rate, currency.name, rc.name, d)
            return rc.rate

        # Sin tasas históricas -> error explícito
        raise ValidationError(
            f"No se encontró tasa de cambio válida para la moneda {currency.name} en la fecha {d} "
            f"para la compañía {company.display_name}. Agrega la tasa en Contabilidad → Configuración → Monedas."
        )

    def _convert_safe_to_company(self, amount, currency_from, date):
        """
        Convierte 'amount' desde 'currency_from' a la moneda de la compañía.
        Si la moneda es la de la compañía o viene vacía, devuelve el monto tal cual.
        """
        company_currency = self.company_id.currency_id
        if not currency_from or currency_from == company_currency:
            return float(amount or 0.0)

        rate_from = self._get_rate_or_previous(currency_from, self.company_id, date)
        # Convención Odoo: convertir a moneda compañía = monto / rate
        return float(amount or 0.0) / float(rate_from or 1.0)

    @api.depends('invoice_date', 'currency_id', 'company_id')
    def _compute_currency_rate(self):
        for record in self:
            try:
                company_curr = record.company_id.currency_id
                inv_curr = record.currency_id or company_curr
                if inv_curr == company_curr:
                    record.currency_rate = 1.0
                else:
                    date = record.invoice_date or fields.Date.context_today(record)
                    rate = record._get_rate_or_previous(inv_curr, record.company_id, date)
                    record.currency_rate = 1 / rate if rate else 1.0
            except ValidationError as e:
                _logger.warning("⚠️ %s", e)
                # Fallback visual para no romper vistas; los cálculos críticos validarán de nuevo
                record.currency_rate = 1.0

    # ===== Helpers de diario =====
    def _journal_is_fiscal(self, journal):
        """
        Devuelve True si el diario es fiscal, usando el campo que exista.
        Prioriza localización (si está instalada); si no, usa x_is_fiscal_journal.
        """
        for fname in ('l10n_do_fiscal_journal', 'l10n_do_is_fiscal_journal', 'x_studio_diario_fiscal'):
            if fname in journal._fields:
                val = bool(getattr(journal, fname))
                _logger.debug("DGII ▶ usando %s=%s en journal %s", fname, val, journal.display_name)
                return val
        val = bool(getattr(journal, 'x_is_fiscal_journal', False))
        _logger.debug("DGII ▶ usando x_is_fiscal_journal=%s en journal %s", val, journal.display_name)
        return val

    def _journal_is_customer_invoice(self, journal):
        """
        True si el diario corresponde a 'Facturas de cliente' (o tipo venta).
        Sirve para forzar envío al API sin importar otros flags.
        """
        name = (getattr(journal, 'name', '') or getattr(journal, 'display_name', '') or '').strip().lower()
        jtype = (getattr(journal, 'type', '') or '').strip().lower()  # 'sale' para ventas
        return ('facturas de cliente' in name) or ('factura de cliente' in name) or (jtype == 'sale')

    # ===== Onchange: limpiar combinaciones inválidas =====
    @api.onchange('move_type')
    def _clear_wrong_ecf_fields(self):
        for rec in self:
            if rec.move_type == 'in_invoice':
                rec.out_invoice_ecf_type = False
            elif rec.move_type == 'out_invoice':
                rec.purchase_invoice_ecf_type = False
    # ===== Mapeo automático: Tipo de Documento Fiscal -> Tipo ECF =====
    @api.onchange('l10n_latam_document_type_id')
    def _onchange_document_type_set_ecf(self):
        """Configura automáticamente el tipo ECF basado en el documento fiscal seleccionado."""
        for rec in self:
            if not rec.l10n_latam_document_type_id:
                continue
            
            doc_name = (rec.l10n_latam_document_type_id.name or '').lower()
            doc_code = (rec.l10n_latam_document_type_id.code or '').upper()
            
            # Solo aplicar para documentos electrónicos (código E)
            if doc_code != 'E':
                continue
            
            # Mapeo de nombre del documento -> tipo ECF
            ecf_mapping = {
                'crédito fiscal': '31',
                'credito fiscal': '31',
                'consumo': '32',
                'nota de débito': '33',
                'nota de debito': '33',
                'nota de crédito': '34',
                'nota de credito': '34',
                'régimen especial': '44',
                'regimen especial': '44',
                'gubernamental': '45',
                'exportación': '46',
                'exportacion': '46',
                'pago al exterior': '47',
            }
            
            # Mapeo para compras
            purchase_mapping = {
                'compras': '41',
                'gasto menor': '43',
            }
            
            # Buscar coincidencia en el nombre del documento
            for key, ecf_type in ecf_mapping.items():
                if key in doc_name:
                    if rec.move_type in ['out_invoice', 'out_refund']:
                        rec.out_invoice_ecf_type = ecf_type
                        _logger.info("DGII ▶ Tipo ECF %s asignado automáticamente por documento '%s'", ecf_type, rec.l10n_latam_document_type_id.name)
                    break
            
            for key, ecf_type in purchase_mapping.items():
                if key in doc_name:
                    if rec.move_type == 'in_invoice':
                        rec.purchase_invoice_ecf_type = ecf_type
                        _logger.info("DGII ▶ Tipo ECF compra %s asignado automáticamente por documento '%s'", ecf_type, rec.l10n_latam_document_type_id.name)
                    break


    # ===== Sincronización de secuencia NCF con DGII =====
    def _sync_ncf_sequence_from_dgii(self, ncf):
        """
        Sincroniza la secuencia local de NCF con el número confirmado por DGII.
        Extrae el número del NCF recibido y actualiza current_sequence en
        l10n_do_account_journal_document_type para que siempre refleje
        el último NCF confirmado por DGII.

        Esto evita NCFs "fantasma" y mantiene la secuencia correcta aunque
        fallen envíos anteriores.
        """
        self.ensure_one()
        if not ncf:
            return

        # Extraer prefijo (ej: E31) y número (ej: 0000000120 -> 120)
        ncf_clean = ncf.strip().upper()
        if len(ncf_clean) < 3:
            _logger.warning("NCF muy corto para sincronizar: %s", ncf)
            return

        # El prefijo son los primeros 3 caracteres (E31, E32, E44, etc.)
        prefix = ncf_clean[:3]
        # El número es el resto (quitando ceros a la izquierda)
        number_str = ncf_clean[3:]

        try:
            sequence_number = int(number_str)
        except ValueError:
            _logger.warning("No se pudo extraer número de secuencia de NCF: %s", ncf)
            return

        # Buscar el tipo de documento fiscal por prefijo
        doc_type = self.env['l10n_latam.document.type'].search([
            ('doc_code_prefix', '=', prefix)
        ], limit=1)

        if not doc_type:
            _logger.warning("No se encontró tipo de documento para prefijo: %s", prefix)
            return

        # Buscar la configuración de secuencia para este journal y tipo de documento
        journal_doc_type = self.env['l10n_do.account.journal.document_type'].search([
            ('journal_id', '=', self.journal_id.id),
            ('l10n_latam_document_type_id', '=', doc_type.id)
        ], limit=1)

        if not journal_doc_type:
            _logger.info("No hay configuración de secuencia para journal %s y doc_type %s",
                        self.journal_id.name, prefix)
            return

        current = journal_doc_type.current_sequence or 0

        # Solo actualizar si el número de DGII es mayor que la secuencia actual
        if sequence_number > current:
            old_seq = current
            journal_doc_type.sudo().write({'current_sequence': sequence_number})
            _logger.info(
                "DGII ▶ Secuencia sincronizada para %s: %d → %d (NCF confirmado: %s)",
                prefix, old_seq, sequence_number, ncf
            )
        else:
            _logger.debug(
                "DGII ▶ Secuencia %s ya está actualizada (local=%d, DGII=%d)",
                prefix, current, sequence_number
            )

    # ===== Flujo de envío =====
    def action_post(self):
        # ANTES del super(): Poner placeholder para evitar que localización genere NCF local
        # Solo para facturas que se enviarán a DGII (facturación electrónica)
        moves_with_placeholder = self.env['account.move']
        for move in self:
            if move._should_send_to_dgii() and 'l10n_do_fiscal_number' in move._fields:
                if not move.l10n_do_fiscal_number:
                    # Poner placeholder para bloquear generación de NCF local
                    move.with_context(check_move_validity=False).write({
                        'l10n_do_fiscal_number': 'PENDING-ECF'
                    })
                    moves_with_placeholder |= move
                    _logger.info("DGII ▶ Placeholder establecido para %s (evita NCF local)", move.name)

        res = super().action_post()

        for move in self:
            # Ventas: lógica existente
            if move._should_send_to_dgii():
                move.api_request()

            # 🔧 Compras: forzar envío al API cuando hay ECF de compra que aplica (41, 43, 47)
            if move.move_type == 'in_invoice' and move.purchase_invoice_ecf_type in ('41', '43', '47'):
                _logger.warning("DGII ▶ Envío FORZADO por tipo de compra (ECF=%s) para %s",
                                move.purchase_invoice_ecf_type, move.name)
                move.with_context(force_dgii_send=True).api_request()

            # 606 siempre que sea compra
            if move.move_type == 'in_invoice':
                try:
                    move._send_to_606_api()
                except ValidationError:
                    raise
                except Exception as e:
                    _logger.exception("❌ Error enviando 606 para %s: %s", move.name, e)

        # Si quedó algún placeholder (API falló), limpiar para que se pueda reintentar
        for move in moves_with_placeholder:
            if move.l10n_do_fiscal_number == 'PENDING-ECF':
                move.with_context(check_move_validity=False).write({
                    'l10n_do_fiscal_number': False
                })
                _logger.warning("DGII ▶ Placeholder limpiado para %s (API probablemente falló)", move.name)

        return res

    def _should_send_to_dgii(self):
        self.ensure_one()

        # Forzar envío si el diario es "Facturas de cliente" (o type='sale')
        if self._journal_is_customer_invoice(self.journal_id):
            _logger.warning(
                "DGII ▶ Envío FORZADO por diario '%s' (type=%s) para %s",
                getattr(self.journal_id, 'name', ''), getattr(self.journal_id, 'type', ''), self.name
            )
            return True

        # Reglas normales (pensadas para ventas)
        if not self.company_id.vat:
            return False
        if not self._journal_is_fiscal(self.journal_id):
            return False
        if not getattr(self.company_id, 'x_studio_facturacion_electronica', False):
            return False
        if self.move_type in ['in_refund', 'in_debit', 'entry']:
            return False
        return True

    def api_request(self):
        self.ensure_one()

        try:
            _logger.info("🧾 Factura: %s", self.name)
            _logger.info("🔍 move_type: %s", self.move_type)
            _logger.info("🔍 out_invoice_ecf_type: %s", self.out_invoice_ecf_type)
            _logger.info("🔍 purchase_invoice_ecf_type: %s", self.purchase_invoice_ecf_type)
            _logger.info("🔍 Diario fiscal: %s", self._journal_is_fiscal(self.journal_id))

            # Forzado por diario o por contexto
            force = bool(self.env.context.get('force_dgii_send')) or self._journal_is_customer_invoice(self.journal_id)
            if force:
                _logger.warning("DGII ▶ Envío FORZADO activo (diario cliente o contexto). Se omiten checks previos.")

            # 0) Reglas para no enviar (omitidas si force=True)
            if not self.company_id.vat and not force:
                _logger.info("⛔ Empresa sin RNC. No se envía a DGII.")
                return
            if not self._journal_is_fiscal(self.journal_id) and not force:
                _logger.info("⛔ Diario no fiscal. No se envía a DGII.")
                return
            if not getattr(self.company_id, 'x_studio_facturacion_electronica', False) and not force:
                _logger.info("⛔ Facturación electrónica desactivada. No se envía a DGII.")
                return
            if self.move_type in ['in_refund', 'in_debit', 'entry'] and not force:
                _logger.info("⛔ Tipo de movimiento %s no enviable. No se envía a DGII.", self.move_type)
                return

            # 1) Validaciones previas (estas NO se omiten con force)
            if not self.invoice_date:
                _logger.warning("⛔ Falta invoice_date. No se envía a DGII.")
                raise ValidationError("Se requiere la fecha de facturación/reembolso para validar este documento.")
            if not self.invoice_line_ids:
                _logger.warning("⛔ La factura no tiene líneas. No se envía a DGII.")
                raise ValidationError("No se puede enviar una factura sin líneas.")
            if self.move_type == 'in_invoice' and self.purchase_invoice_ecf_type == '0' and not force:
                _logger.info("ℹ️ Compra con ECF '0' (Factura de Compras Fiscal). No se enviará a la DGII.")
                return
            if self.move_type == 'in_invoice' and self.out_invoice_ecf_type:
                _logger.warning(
                    "⚠️ Factura %s de tipo COMPRA tiene ECF de CLIENTE (%s). Se limpia.",
                    self.name, self.out_invoice_ecf_type
                )
                self.out_invoice_ecf_type = False

            # 2) Elegir función de construcción
            build_function = None
            if self.move_type == 'out_invoice':
                build_function = {
                    '31': build_json_out_invoice,
                    '32': build_json_out_invoice,
                    '33': build_json_out_debit,
                    '34': build_json_refund,
                    '44': build_json_regimen_especial,
                    '45': build_json_gubernamental,
                    '46': build_json_exportacion,
                    '47': build_json_pago_exterior,
                }.get(self.out_invoice_ecf_type)
            elif self.move_type == 'out_refund':
                build_function = build_json_refund
            elif self.move_type == 'in_invoice':
                build_function = {
                    '41': build_json_purchase_invoice,
                    '43': build_json_purchase_invoice,
                    '47': build_json_pago_exterior,
                }.get(self.purchase_invoice_ecf_type)
            if not build_function:
                _logger.warning(
                    "⛔ No se encontró función JSON para move_type=%s y ECF=%s/%s. No se envía.",
                    self.move_type, self.out_invoice_ecf_type, self.purchase_invoice_ecf_type
                )
                return

            ambiente = 'ecf' if self.company_id.x_studio_ambiente_produccion else 'testecf'
            _logger.info(
                "🔄 Enviando factura %s (tipo %s) al API de PymeSecf | ambiente=%s",
                self.name, self.move_type, ambiente
            )

            url, headers, params, body = build_function(self, ambiente)

            # Validar si la factura ya fue emitida (build_function retorna None)
            if url is None:
                _logger.info("⏭️ Factura %s ya tiene e-NCF asignado. No se re-envía.", self.name)
                return

            log_request(url, params, body)

            _logger.info("📤 URL: %s", url)
            _logger.info("📤 Headers:\n%s", json.dumps(headers, indent=2))
            _logger.info("📤 Parámetros:\n%s", json.dumps(params, indent=2))
            _logger.info("📤 Cuerpo JSON enviado:\n%s", json.dumps(body, indent=2))

            try:
                response = requests.post(url, headers=headers, params=params, json=body, timeout=30)
                _logger.info("📥 Código de respuesta HTTP: %s", response.status_code)
                _logger.info("📥 Respuesta cruda:\n%s", response.text)
            except requests.RequestException:
                _logger.exception("❌ Error HTTP al conectar con PymeSecf:")
                raise ValidationError("No se pudo conectar con el API de PymeSecf.")

            response_data = handle_api_response(response, body, params)

            # Validar campos requeridos en la respuesta
            required_fields = ['ncf', 'fechaYHoraFirmaDigital', 'codigoDeSeguridad', 'qrCode']
            missing_fields = [f for f in required_fields if f not in response_data]

            if missing_fields:
                error_msg = response_data.get('error', 'Error desconocido')
                _logger.error("❌ Campos faltantes en respuesta: %s. Respuesta: %s", missing_fields, response_data)
                raise ValidationError(
                    f"DGII no devolvió todos los campos requeridos. Campos faltantes: {', '.join(missing_fields)}\n\n"
                    f"Error: {error_msg}\n\n"
                    f"Verifique la configuración y vuelva a intentar."
                )
            else:
                date_format = '%d-%m-%Y %H:%M:%S'
                digital_signature_date = datetime.strptime(response_data['fechaYHoraFirmaDigital'], date_format)

                if self.move_type == 'out_invoice':
                    self.out_invoice_e_ncf = response_data['ncf']
                    self.out_invoice_digital_signature_date = digital_signature_date
                    self.out_invoice_security_code = response_data['codigoDeSeguridad']
                    self.out_invoice_fiscal_qr = response_data['qrCode']
                    self.ref = self.out_invoice_e_ncf
                    # Sincronizar e-NCF con campo de localización dominicana
                    # Usar check_move_validity=False para permitir escritura en factura posteada
                    if 'l10n_do_fiscal_number' in self._fields:
                        self.with_context(check_move_validity=False).write({
                            'l10n_do_fiscal_number': response_data['ncf']
                        })
                        _logger.info("Sincronizado l10n_do_fiscal_number = %s", response_data['ncf'])
                    # Sincronizar secuencia local con NCF confirmado por DGII
                    try:
                        self._sync_ncf_sequence_from_dgii(response_data['ncf'])
                    except Exception as sync_err:
                        _logger.warning("⚠️ Error sincronizando secuencia (NCF ya guardado): %s", sync_err)

                elif self.move_type == 'out_refund':
                    self.out_refund_e_ncf = response_data['ncf']
                    self.out_refund_digital_signature_date = digital_signature_date
                    self.out_refund_security_code = response_data['codigoDeSeguridad']
                    self.out_refund_qr = response_data['qrCode']
                    self.ref = self.out_refund_e_ncf
                    # Sincronizar e-NCF con campo de localización dominicana
                    if 'l10n_do_fiscal_number' in self._fields:
                        self.with_context(check_move_validity=False).write({
                            'l10n_do_fiscal_number': response_data['ncf']
                        })
                        _logger.info("Sincronizado l10n_do_fiscal_number = %s", response_data['ncf'])
                    # Sincronizar secuencia local con NCF confirmado por DGII
                    try:
                        self._sync_ncf_sequence_from_dgii(response_data['ncf'])
                    except Exception as sync_err:
                        _logger.warning("⚠️ Error sincronizando secuencia (NCF ya guardado): %s", sync_err)

                elif self.move_type == 'in_invoice':
                    # Determinar si viene de orden de compra
                    purchase_order = self.env['purchase.order'].search([('invoice_ids', 'in', [self.id])], limit=1)

                    if purchase_order:
                        # Guardar en campos de orden de compra
                        self.purchase_order_e_ncf = response_data['ncf']
                        self.purchase_order_digital_signature_date = digital_signature_date
                        self.purchase_order_security_code = response_data['codigoDeSeguridad']
                        self.purchase_order_fiscal_qr = response_data['qrCode']
                        self.ref = self.purchase_order_e_ncf
                        _logger.info("📦 Guardado en campos purchase_order_* (origen: orden de compra)")
                    else:
                        # Guardar en campos de gasto (hoja de gasto o gasto menor)
                        self.expense_e_ncf = response_data['ncf']
                        self.expense_digital_signature_date = digital_signature_date
                        self.expense_security_code = response_data['codigoDeSeguridad']
                        self.expense_fiscal_qr = response_data['qrCode']
                        self.ref = self.expense_e_ncf
                        _logger.info("🧾 Guardado en campos expense_* (origen: gasto/expense)")
                    # Sincronizar e-NCF con campo de localización dominicana
                    if 'l10n_do_fiscal_number' in self._fields:
                        self.with_context(check_move_validity=False).write({
                            'l10n_do_fiscal_number': response_data['ncf']
                        })
                        _logger.info("Sincronizado l10n_do_fiscal_number = %s", response_data['ncf'])
                    # Sincronizar secuencia local con NCF confirmado por DGII
                    try:
                        self._sync_ncf_sequence_from_dgii(response_data['ncf'])
                    except Exception as sync_err:
                        _logger.warning("⚠️ Error sincronizando secuencia (NCF ya guardado): %s", sync_err)

            _logger.info("✅ Proceso API finalizado para %s", self.name)

        except ValidationError:
            raise
        except Exception as e:
            _logger.exception("❌ Excepción no controlada en api_request: %s", e)
            raise ValidationError("Ocurrió un error al preparar o enviar el ECF. Revisa el log para detalles.")

    # ===================== INTEGRACIÓN 606 (PymeSECF) =====================

    # --- Utils de logging seguro ---
    @staticmethod
    def _mask_headers_for_log(h):
        if not h:
            return {}
        masked = dict(h)
        auth = masked.get('Authorization') or masked.get('authorization')
        if auth and isinstance(auth, str) and auth.lower().startswith('bearer '):
            tail = auth[-6:] if len(auth) > 10 else '******'
            masked['Authorization'] = f'Bearer ***{tail}'
        return masked

    @staticmethod
    def _dump_json_for_log(obj):
        try:
            return json.dumps(obj, ensure_ascii=False, indent=2, default=str)
        except Exception:
            return str(obj)

    # --- Config / Headers ---
    def _606_base_url(self):
        base = (self.company_id.pymesecf_606_base_url or '').strip().rstrip('/')
        return base or 'https://pymesecf.com/api/_606'

    def _606_headers(self):
        token = (self.company_id.pymesecf_606_token or '').strip()
        headers = {
            'Content-Type': 'application/json; charset=utf-8',
            'Accept': 'application/json',
        }
        if token:
            headers['Authorization'] = f'Bearer {token}'
        return headers

    # --- Clasificadores de impuestos ---
    @staticmethod
    def _is_itbis(tax):
        gname = (tax.tax_group_id.name or '').upper()
        gcode = (getattr(tax.tax_group_id, 'l10n_do_code', '') or '').upper()
        tname = (tax.name or '').upper()
        return ('ITBIS' in gname) or ('ITBIS' in gcode) or ('ITBIS' in tname)

    @staticmethod
    def _is_isr(tax):
        gname = (tax.tax_group_id.name or '').upper()
        gcode = (getattr(tax.tax_group_id, 'l10n_do_code', '') or '').upper()
        tname = (tax.name or '').upper()
        return ('ISR' in gname) or ('RENTA' in gname) or ('ISR' in gcode) or ('RENTA' in tname)

    @staticmethod
    def _is_selectivo(tax):
        gname = (tax.tax_group_id.name or '').upper()
        return 'SELECTIVO' in gname or 'ISC' in gname

    @staticmethod
    def _is_propina_legal(tax):
        gname = (tax.tax_group_id.name or '').upper()
        tname = (tax.name or '').upper()
        return 'PROPINA' in gname or 'PROPINA' in tname

    # --- Compat helpers: tipo de cuenta (v14+ y anteriores) ---
    def _account_kind(self, acc):
        if not acc:
            return ''
        t = getattr(acc, 'account_type', None)  # Odoo 15+
        if t:
            return t or ''
        ut = getattr(acc, 'user_type_id', False)  # Odoo antiguas
        t2 = getattr(ut, 'type', None)
        if t2:
            return t2 or ''
        return getattr(acc, 'internal_type', '') or ''

    def _is_payable_or_receivable(self, acc):
        return self._account_kind(acc) in ('payable', 'receivable')

    # --- Helpers de fechas / pagos ---
    def _606_payment_date(self):
        """Fecha de pago para 606: usa la más reciente de los pagos reconciliados; si no, hoy."""
        self.ensure_one()
        pay_dates = []
        recon_lines = self.line_ids.filtered(lambda l: self._is_payable_or_receivable(l.account_id))
        _logger.info("606 ▶ líneas conciliables encontradas: %s", len(recon_lines))
        for l in recon_lines:
            pairs = (l.matched_debit_ids | l.matched_credit_ids)
            for pr in pairs:
                other_ml = pr.debit_move_id if pr.credit_move_id == l else pr.credit_move_id
                if other_ml and other_ml.move_id and other_ml.move_id.date:
                    pay_dates.append(other_ml.move_id.date)
        if pay_dates:
            last_date = max(pay_dates)
            _logger.info("606 ▶ fecha de pago detectada: %s (de %s conciliaciones)", last_date, len(pay_dates))
            return last_date
        today = fields.Date.context_today(self)
        _logger.info("606 ▶ sin pagos reconciliados; usando fecha actual: %s", today)
        return today

    # Alternativas de formato de período
    def _build_606_periodos(self):
        d = (self.invoice_date or fields.Date.context_today(self))
        return [d.strftime("%Y%m"), d.strftime("%Y-%m"), d.strftime("%Y/%m")]

    @staticmethod
    def _extract_int_from_location(location: str):
        try:
            if not location:
                return None
            tail = location.rstrip('/').split('/')[-1]
            return int(tail)
        except Exception:
            return None

    @staticmethod
    def _extract_header_id_from_json(data):
        """Devuelve el ID del header desde el JSON del API sin importar la clave."""
        if not isinstance(data, dict):
            return None
        for key in ['header_id', 'HeaderId', 'headerId', 'id', 'value', 'formulario606Id']:
            v = data.get(key)
            if v is not None:
                try:
                    return int(v)
                except Exception:
                    try:
                        return int(str(v).strip())
                    except Exception:
                        continue
        return None

    def _try_fetch_606_header_id(self, periodo, rnc):
        base = self._606_base_url()
        headers = self._606_headers()
        url = f"{base}/Header"
        params = {"rncEmisor": rnc, "periodo": periodo}
        try:
            _logger.info("606 ▶ GET Header (buscar ID) URL=%s params=%s", url, params)
            resp = requests.get(url, headers=headers, params=params, timeout=30)
            _logger.info("606 ◀ GET Header status=%s body=%s", resp.status_code, resp.text)
            if resp.status_code < 300:
                try:
                    data = resp.json()
                except Exception:
                    data = None
                if isinstance(data, dict):
                    hid = self._extract_header_id_from_json(data)
                    if hid:
                        return hid
                if isinstance(data, list) and data:
                    first = data[0]
                    if isinstance(first, dict):
                        hid = self._extract_header_id_from_json(first)
                        if hid:
                            return hid
        except Exception:
            _logger.exception("606: error buscando header ID.")
        return None

    # --- Tipo de identificación (1=RNC, 2=Cédula, 3=Pasaporte/Otro) ---
    def _get_606_tipo_id(self):
        self.ensure_one()
        vat = (self.partner_id.vat or '').strip()
        if not vat:
            return 3
        vclean = re.sub(r'[^0-9]', '', vat)
        if vclean.isdigit():
            if len(vclean) in (9, 10):
                return 1
            if len(vclean) == 11:
                return 2
        return 3

    # --- Totales 606 (uno u otro + override por ISR retenido) ---
    def _compute_606_totals(self):
        """
        Totales en moneda de la compañía.
        - montoServicios y montoBienes: siempre uno u otro (total bruto sin ITBIS).
        - Si HAY retención ISR => forzar TODO el bruto a Servicios (aunque el producto sea Bien).
        - Impuestos desde líneas de impuesto (tax_line_id).
        """
        self.ensure_one()
        move = self

        bruto_serv = 0.0
        bruto_bienes = 0.0
        itbis_facturado = 0.0
        itbis_retenido = 0.0
        isr_retenido = 0.0
        isr_percibido = 0.0
        selectivo = 0.0
        otros_impuestos = 0.0
        propina_legal = 0.0

        company_currency = move.company_id.currency_id
        date = move.invoice_date or fields.Date.context_today(move)

        # 1) Bruto por tipo de línea usando price_subtotal (sin ITBIS, con descuentos)
        for line in move.invoice_line_ids.filtered(lambda l: not l.display_type):
            subtotal_doc = float(line.price_subtotal or 0.0)
            # Moneda de línea -> si no existe, la del move -> si no, la de la compañía
            line_curr = line.currency_id or move.currency_id or company_currency
            subtotal_company = self._convert_safe_to_company(subtotal_doc, line_curr, date)
            subtotal_company = abs(subtotal_company)
            if line.product_id and line.product_id.type == 'service':
                bruto_serv += subtotal_company
            else:
                bruto_bienes += subtotal_company

        total_bruto = bruto_serv + bruto_bienes

        # Fallbacks si el bruto quedó 0
        if round(total_bruto, 2) == 0.0:
            total_untaxed_doc = float(move.amount_untaxed or 0.0)
            total_bruto = self._convert_safe_to_company(abs(total_untaxed_doc), move.currency_id or company_currency, date)
            _logger.info("606 ▶ Fallback total_bruto desde amount_untaxed: %.2f", total_bruto)
        if round(total_bruto, 2) == 0.0:
            total_from_balance = sum(
                abs(l.balance) for l in move.invoice_line_ids.filtered(lambda l: not l.display_type and not l.tax_line_id)
            )
            if total_from_balance:
                total_bruto = total_from_balance
                _logger.info("606 ▶ Fallback total_bruto desde balances de líneas: %.2f", total_bruto)

        # 2) Impuestos desde líneas de impuesto (ya en moneda de la compañía)
        for tl in move.line_ids.filtered(lambda l: l.tax_line_id):
            amt = float(tl.balance or 0.0)
            tax = tl.tax_line_id

            if self._is_itbis(tax):
                if amt >= 0:
                    itbis_facturado += amt
                else:
                    itbis_retenido += abs(amt)

            elif self._is_isr(tax):
                if amt < 0:
                    isr_retenido += abs(amt)
                else:
                    isr_percibido += amt

            elif self._is_selectivo(tax):
                if amt >= 0:
                    selectivo += amt
                else:
                    otros_impuestos += abs(amt)

            elif self._is_propina_legal(tax):
                if amt >= 0:
                    propina_legal += amt
                else:
                    otros_impuestos += abs(amt)
            else:
                otros_impuestos += abs(amt) if amt < 0 else amt

        # 3) Clasificación Bienes/Servicios
        if isr_retenido > 0:
            monto_servicios = total_bruto
            monto_bienes = 0.0
            _logger.info("606 ▶ ISR retenido > 0: forzando montoServicios=%.2f y montoBienes=0.00", total_bruto)
        else:
            if bruto_serv > 0 and bruto_bienes == 0:
                servicios_domina = True
            elif bruto_bienes > 0 and bruto_serv == 0:
                servicios_domina = False
            elif bruto_serv == 0 and bruto_bienes == 0:
                first_line = self.invoice_line_ids.filtered(lambda l: not l.display_type)[:1]
                if first_line and first_line.product_id and first_line.product_id.type == 'service':
                    servicios_domina = True
                else:
                    servicios_domina = False
            else:
                servicios_domina = bruto_serv >= bruto_bienes

            monto_servicios = total_bruto if servicios_domina else 0.0
            monto_bienes = total_bruto if not servicios_domina else 0.0

        # 4) Tipo de retención ISR
        tipo_ret_isr = 0
        if isr_retenido > 0:
            tipo_ret_isr = 2

        totals = {
            'montoBienes': round(monto_bienes, 2),
            'montoServicios': round(monto_servicios, 2),
            'itbisFacturado': round(itbis_facturado, 2),
            'itbisRetenido': round(itbis_retenido, 2),
            'itbisProporcional': 0.0,
            'itbisCosto': 0.0,
            'itbisAdelantar': round(itbis_facturado, 2),
            'itbisPercibido': 0.0,
            'tipoRetencionIsr': int(tipo_ret_isr),
            'montoRetencionRenta': round(isr_retenido, 2),
            'isrPercibido': round(isr_percibido, 2),
            'selectivoConsumo': round(selectivo, 2),
            'otrosImpuestos': round(otros_impuestos, 2),
            'propinaLegal': round(propina_legal, 2),
        }

        _logger.info(
            "606 ▶ Totales (company) — bruto_serv=%.2f, bruto_bienes=%.2f, total=%.2f, totals=%s",
            bruto_serv, bruto_bienes, total_bruto, json.dumps(totals, ensure_ascii=False)
        )
        return totals

    # ---- Header payload ----
    def _build_606_header_payload(self, cantidad_registros=1, periodo_str=None, publicado=False):
        self.ensure_one()
        rnc = (self.company_id.vat or '').replace('-', '').strip()
        if not rnc or not rnc.isdigit():
            raise ValidationError("RNC de la compañía inválido para 606 (vacío o con caracteres no numéricos).")
        if not periodo_str:
            periodo_str = (self.invoice_date or fields.Date.context_today(self)).strftime("%Y%m")
        return {
            "id": 0,
            "rncEmisor": rnc,
            "periodo": periodo_str,  # YYYYMM
            "cantidadRegistros": int(cantidad_registros),
            "fechaCreacion": fields.Datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "status": True,
            "publicado": bool(publicado),
        }

    def _build_606_detail_payload(self):
        self.ensure_one()
        totals = self._compute_606_totals()
        move = self

        rnc_prov = (move.partner_id.vat or '').replace('-', '').strip()
        ncf = move.expense_e_ncf or move.ref or ''
        ncf_mod = ''  # NC/ND de compra si aplicara

        # tipoBienesServicios: 1=bienes, 2=servicios (lo determinamos por los totales)
        tipo_bys = 2 if totals['montoServicios'] > 0 else 1
        forma_pago = 1 if move.payment_state == 'paid' else 2

        # Tipo de identificación (1=RNC, 2=Cédula, 3=Pasaporte/Otro)
        tipo_id = self._get_606_tipo_id()

        fecha_comp = (move.invoice_date or fields.Date.context_today(move)).strftime("%Y-%m-%dT00:00:00.000Z")
        fecha_pag = self._606_payment_date().strftime("%Y-%m-%dT00:00:00.000Z")

        detail = [{
            "id": 0,
            "formulario606Id": 0,
            "rncProveedor": rnc_prov,
            "tipoId": int(tipo_id),
            "tipoBienesServicios": int(tipo_bys),
            "ncf": ncf,
            "ncfModificado": ncf_mod,
            "fechaComprobante": fecha_comp,
            "fechaPago": fecha_pag,
            "montoServicios": totals['montoServicios'],
            "montoBienes": totals['montoBienes'],
            "itbisFacturado": totals['itbisFacturado'],
            "itbisRetenido": totals['itbisRetenido'],
            "itbisProporcional": totals['itbisProporcional'],
            "itbisCosto": totals['itbisCosto'],
            "itbisAdelantar": totals['itbisAdelantar'],
            "itbisPercibido": totals['itbisPercibido'],
            "tipoRetencionIsr": totals['tipoRetencionIsr'],
            "montoRetencionRenta": totals['montoRetencionRenta'],
            "isrPercibido": totals['isrPercibido'],
            "selectivoConsumo": totals['selectivoConsumo'],
            "otrosImpuestos": totals['otrosImpuestos'],
            "propinaLegal": totals['propina_legal'] if 'propina_legal' in totals else totals['propinaLegal'],
            "formaPago": int(forma_pago),
            "status": True
        }]
        _logger.info("606 ▶ Detail payload generado:\n%s", json.dumps(detail, ensure_ascii=False, indent=2))
        return detail

    def _send_to_606_api(self):
        """Crea/actualiza Header (PUT) y crea Detalle (POST) ATADO al Header, logueando JSON enviados."""
        self.ensure_one()
        if self.move_type != 'in_invoice':
            return

        base = self._606_base_url()
        headers = self._606_headers()
        masked_headers = self._mask_headers_for_log(headers)

        details = self._build_606_detail_payload()
        details_count = len(details)

        # 1) PUT Header (publicado=False) probando formatos de periodo
        header_url = f"{base}/Header"
        rnc = (self.company_id.vat or '').replace('-', '').strip()
        header_id = None
        periodo_usado = None

        for periodo in self._build_606_periodos():
            payload_h = self._build_606_header_payload(
                cantidad_registros=details_count,
                periodo_str=periodo,
                publicado=False
            )
            _logger.info("606 ▶ PUT Header periodo=%s\nURL: %s\nHeaders: %s\nBody:\n%s",
                         periodo, header_url, self._dump_json_for_log(masked_headers),
                         self._dump_json_for_log(payload_h))

            resp_h = requests.put(header_url, headers=headers, json=payload_h, timeout=30)
            _logger.info("606 ◀ Header status=%s body=%s", resp_h.status_code, resp_h.text)

            if resp_h.status_code >= 300:
                continue

            periodo_usado = periodo

            # a) intenta leer id directo
            try:
                data = resp_h.json() or {}
            except Exception:
                data = {}

            header_id = self._extract_header_id_from_json(data)

            # b) intenta por Location
            if not header_id:
                header_id = self._extract_int_from_location(resp_h.headers.get('Location'))

            # c) GET de rescate
            if not header_id:
                _logger.info("606: Header aceptado. Respuesta sin ID explícito. cuerpo=%s", data)
                header_id = self._try_fetch_606_header_id(periodo_usado, rnc)

            if header_id:
                _logger.info("606 ✔ Header creado/actualizado. header_id=%s (periodo=%s)", header_id, periodo_usado)

            break  # dejamos de intentar otros formatos si uno fue aceptado

        if periodo_usado is None:
            raise ValidationError("No se pudo crear/actualizar el Header del 606 (PUT). Revisa logs para detalle.")

        if not header_id:
            raise ValidationError("No se pudo obtener el ID del Header del 606; no se enviarán detalles para evitar registros huérfanos.")

        # 2) POST Detalle (array) con formulario606Id
        for d in details:
            d['formulario606Id'] = int(header_id)

        detail_url = f"{base}/CreateDetalle"
        _logger.info("606 ▶ POST Detalle\nURL: %s\nHeaders: %s\nBody:\n%s",
                     detail_url, self._dump_json_for_log(masked_headers),
                     self._dump_json_for_log(details))

        resp_d = requests.post(detail_url, headers=headers, json=details, timeout=30)
        _logger.info("606 ◀ Detalle status=%s body=%s", resp_d.status_code, resp_d.text)

        if resp_d.status_code >= 300:
            raise ValidationError(
                f"No se pudo crear el Detalle del 606. HTTP={resp_d.status_code} Respuesta={resp_d.text}"
            )

        # 3) Verificación (opcional)
        try:
            check_url = f"{base}/Detalle"
            params = {'HeaderId': int(header_id)}
            _logger.info("606 ▶ GET Detalle (verificación) URL: %s params=%s", check_url, params)
            resp_g = requests.get(check_url, headers=headers, params=params, timeout=30)
            _logger.info("606 ◀ GET Detalle status=%s body=%s", resp_g.status_code, resp_g.text)
        except Exception:
            _logger.exception("606: error verificando detalles.")

        _logger.info("✅ 606 enviado (periodo=%s, HeaderId=%s).", periodo_usado, header_id)
