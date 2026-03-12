# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    respond_io_access_token = fields.Char(
        string='Respond.io Access Token',
        config_parameter='respond_integration.access_token',
    )
    respond_io_space_id = fields.Char(
        string='Respond.io Space ID',
        config_parameter='respond_integration.space_id',
    )
    respond_io_channel_id = fields.Char(
        string='Respond.io Channel ID',
        config_parameter='respond_integration.channel_id',
    )
    respond_io_template_1_id = fields.Char(
        string='Respond.io Template 1 ID',
        config_parameter='respond_integration.template_1_id',
    )
    respond_io_template_2_id = fields.Char(
        string='Respond.io Template 2 ID',
        config_parameter='respond_integration.template_2_id',
    )

    def action_sync_respond_io_contacts(self):
        """Sincroniza contactos de Respond.io con Odoo (empareja por email/teléfono)."""
        self.ensure_one()
        return self.env['res.partner']._sync_respond_io_contacts()
