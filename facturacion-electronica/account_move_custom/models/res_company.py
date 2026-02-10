# -*- coding: utf-8 -*-
from odoo import models, fields

class ResCompany(models.Model):
    _inherit = 'res.company'

    pymesecf_606_base_url = fields.Char(
        string='PymeSECF 606 Base URL',
        default='https://pymesecf.com/api/_606'
    )
    pymesecf_606_token = fields.Char(
        string='PymeSECF 606 Token (Bearer)'
    )
