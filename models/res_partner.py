# -*- coding: utf-8 -*-

import re
import logging
import requests
from datetime import datetime

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Documentación: https://developers.respond.io/docs/api/0759d02787ab3-list-the-contacts
# Endpoint correcto (v2, POST): https://api.respond.io/v2/contact/list
RESPOND_IO_CONTACT_LIST_URL = 'https://api.respond.io/v2/contact/list'

# IDs de prueba proporcionados por el cliente
RESPOND_IO_TEST_SPACE_ID = '336735'
RESPOND_IO_TEST_CONTACT_ID = '408876256'
RESPOND_IO_TEST_CHANNEL_ID = '428840'
RESPOND_IO_TEMPLATE_1_ID = '46892927'
RESPOND_IO_TEMPLATE_2_ID = '46730832'


def _normalize_phone(phone):
    """Deja solo dígitos para comparar teléfonos."""
    if not phone or not isinstance(phone, str):
        return ''
    return re.sub(r'\D', '', phone)


def _normalize_email(email):
    """Email en minúsculas para comparar."""
    if not email or not isinstance(email, str):
        return ''
    return (email or '').strip().lower()


class ResPartner(models.Model):
    _inherit = 'res.partner'

    respond_io_contact_id = fields.Char(
        string='Respond.io Contact ID',
        index='btree_not_null',
        copy=False,
        help='ID del contacto en Respond.io (se rellena al sincronizar).',
    )
    respond_io_status = fields.Char(
        string='Respond.io Status',
        readonly=True,
    )
    respond_io_tags = fields.Char(
        string='Respond.io Tags',
        readonly=True,
        help='Lista de etiquetas en Respond.io (separadas por comas).',
    )
    respond_io_assignee_name = fields.Char(
        string='Respond.io Assignee',
        readonly=True,
    )
    respond_io_assignee_email = fields.Char(
        string='Respond.io Assignee Email',
        readonly=True,
    )
    respond_io_lifecycle = fields.Char(
        string='Respond.io Lifecycle',
        readonly=True,
    )
    respond_io_language = fields.Char(
        string='Respond.io Language',
        readonly=True,
    )
    respond_io_profile_pic = fields.Char(
        string='Respond.io Profile Picture URL',
        readonly=True,
    )
    respond_io_country_code = fields.Char(
        string='Respond.io Country Code',
        readonly=True,
    )
    respond_io_created_at = fields.Datetime(
        string='Respond.io Created At',
        readonly=True,
        help='Fecha/hora de creación del contacto en Respond.io.',
    )
    respond_io_custom_fields = fields.Text(
        string='Respond.io Custom Fields',
        readonly=True,
        help='Custom fields de Respond.io en formato nombre: valor (una por línea).',
    )
    x_ad_id = fields.Char(
        string='Ad ID (tracking)',
        help='Valor que se enviará al campo ad_id del contacto Respond.io.',
    )

    def _get_respond_io_headers(self):
        token = self.env['ir.config_parameter'].sudo().get_param(
            'respond_integration.access_token'
        )
        if not token:
            raise UserError(_(
                'Configura el Access Token de Respond.io en '
                'Ajustes → General → Respond.io Access Token.'
            ))
        return {
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        }

    def _get_respond_io_ids(self):
        """Devuelve spaceId, channelId y templateIds desde parámetros o constantes de prueba."""
        icp = self.env['ir.config_parameter'].sudo()
        space_id = icp.get_param('respond_integration.space_id') or RESPOND_IO_TEST_SPACE_ID
        channel_id = icp.get_param('respond_integration.channel_id') or RESPOND_IO_TEST_CHANNEL_ID
        template_1_id = icp.get_param('respond_integration.template_1_id') or RESPOND_IO_TEMPLATE_1_ID
        template_2_id = icp.get_param('respond_integration.template_2_id') or RESPOND_IO_TEMPLATE_2_ID
        return {
            'space_id': str(space_id),
            'channel_id': str(channel_id),
            'template_1_id': str(template_1_id),
            'template_2_id': str(template_2_id),
        }

    def _respond_io_request(self, method, url, json=None, timeout=30):
        """Wrapper genérico con logging y manejo de errores."""
        headers = self._get_respond_io_headers()
        _logger.info('Respond.io request %s %s payload=%s', method, url, json)
        try:
            resp = requests.request(method=method, url=url, headers=headers, json=json, timeout=timeout)
            resp.raise_for_status()
        except requests.RequestException as e:
            _logger.exception('Error en llamada Respond.io (%s %s): %s', method, url, e)
            raise UserError(_('Error al llamar a Respond.io: %s') % str(e)) from e
        try:
            data = resp.json()
        except ValueError:
            data = {}
        _logger.info('Respond.io respuesta %s %s status=%s body=%s', method, url, resp.status_code, data)
        return data

    @api.model
    def _fetch_respond_io_contacts(self):
        """
        Obtiene todos los contactos de Respond.io (con paginación).
        Devuelve lista de dict con: contactId/id, email(s), phone(s).
        """
        headers = self._get_respond_io_headers()
        all_contacts = []
        next_url = RESPOND_IO_CONTACT_LIST_URL
        body = {
            'search': '',
            'filter': {
                '$and': [],
            },
            # Usa tu zona horaria; aquí dejamos un valor por defecto genérico.
            'timezone': 'UTC',
        }

        while next_url:
            try:
                r = requests.post(next_url, headers=headers, json=body, timeout=30)
                r.raise_for_status()
                data = r.json()
            except requests.RequestException as e:
                _logger.exception('Respond.io API error: %s', e)
                raise UserError(_(
                    'Error al conectar con Respond.io: %s'
                ) % str(e)) from e
            except ValueError as e:
                _logger.exception('Respond.io invalid JSON: %s', e)
                raise UserError(_('Respuesta inválida de Respond.io.')) from e

            if not isinstance(data, dict):
                _logger.warning('Respond.io unexpected payload: %s', data)
                break

            raw_list = data.get('items') or []
            if not isinstance(raw_list, list):
                raw_list = []

            for c in raw_list:
                if not isinstance(c, dict):
                    continue
                # ID de contacto
                contact_id = c.get('id')
                if not contact_id:
                    continue
                email = c.get('email')
                phone = c.get('phone')
                first_name = (c.get('firstName') or '').strip()
                last_name = (c.get('lastName') or '').strip()
                emails = [email] if email else []
                phones = [phone] if phone else []
                all_contacts.append({
                    'contactId': str(contact_id),
                    'emails': [e for e in emails if e],
                    'phones': [_normalize_phone(p) for p in phones if p],
                    'first_name': first_name,
                    'last_name': last_name,
                })

            # Paginación: siguiente URL en data['pagination']['next']
            pagination = data.get('pagination') or {}
            next_url = pagination.get('next') or None

        return all_contacts

    @api.model
    def _sync_respond_io_contacts(self):
        """
        Compara contactos de Respond.io con res.partner por email o teléfono
        y asigna respond_io_contact_id donde coincidan.
        """
        contacts = self._fetch_respond_io_contacts()
        updated = 0
        for rec in contacts:
            contact_id = rec['contactId']
            emails_norm = [_normalize_email(e) for e in rec['emails']]
            phones_norm = [p for p in rec['phones'] if p]

            # Buscar partner por email (insensible a mayúsculas) o por teléfono (solo dígitos)
            partner = None
            for e in emails_norm:
                if not e:
                    continue
                partner = self.env['res.partner'].search([
                    ('email', 'ilike', e)
                ], limit=1)
                if partner:
                    break
            if not partner and phones_norm:
                for p in phones_norm:
                    if not p or len(p) < 6:
                        continue
                    # En Odoo el teléfono puede tener espacios/guiones; buscamos por coincidencia de dígitos
                    partner = self.env['res.partner'].search([
                        '|',
                        ('phone', 'ilike', '%' + p + '%'),
                        ('mobile', 'ilike', '%' + p + '%'),
                    ], limit=1)
                    if partner:
                        break

            # Si encontramos partner, solo actualizamos el ID.
            if partner:
                if partner.respond_io_contact_id != contact_id:
                    partner.respond_io_contact_id = contact_id
                    updated += 1
                continue

            # Si no existe en Odoo, lo creamos con los datos básicos disponibles.
            vals = {
                'respond_io_contact_id': contact_id,
            }
            # Usamos email y teléfono directos de Respond.io (no normalizados)
            original_emails = rec['emails']
            original_phones = rec['phones']
            if original_emails:
                vals['email'] = original_emails[0]
            if original_phones:
                # Guardamos el teléfono en mobile por defecto
                vals['mobile'] = original_phones[0]

            # Nombre obligatorio en Odoo:
            # 1) firstName + lastName de Respond.io,
            # 2) email,
            # 3) teléfono,
            # 4) fallback con el ID de Respond.io.
            first_name = (rec.get('first_name') or '').strip()
            last_name = (rec.get('last_name') or '').strip()
            full_name = (first_name + ' ' + last_name).strip()
            name = None
            email_for_name = vals.get('email')
            mobile_for_name = vals.get('mobile')
            if full_name:
                name = full_name
            elif email_for_name:
                name = email_for_name
            elif mobile_for_name:
                name = mobile_for_name
            else:
                name = f'Respond.io {contact_id}'
            vals['name'] = name

            self.env['res.partner'].create(vals)
            updated += 1

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Sincronización Respond.io'),
                'message': _(
                    'Se procesaron %(total)s contactos; %(updated)s contactos de Odoo actualizados con ID de Respond.io.'
                ) % {'total': len(contacts), 'updated': updated},
                'type': 'success',
                'sticky': False,
            },
        }

    # ------------------------------------------
    # Sincronización de Odoo -> Respond.io
    # ------------------------------------------

    def _push_to_respond_io(self):
        """Actualiza el contacto en Respond.io cuando se cambia en Odoo."""
        headers = self._get_respond_io_headers()
        for partner in self.filtered('respond_io_contact_id'):
            identifier = f"id:{partner.respond_io_contact_id}"
            # Nombre → firstName / lastName (split muy simple)
            full_name = (partner.name or '').strip()
            first_name = full_name
            last_name = ''
            if ' ' in full_name:
                parts = full_name.split(' ', 1)
                first_name, last_name = parts[0], parts[1]

            body = {
                'firstName': first_name or '',
                'lastName': last_name or None,
                'phone': partner.mobile or partner.phone or None,
                'email': partner.email or None,
            }

            url = f"https://api.respond.io/v2/contact/{identifier}"
            try:
                resp = requests.put(url, headers=headers, json=body, timeout=30)
                resp.raise_for_status()
            except requests.RequestException as e:
                # No bloqueamos el guardado en Odoo, solo registramos el error.
                _logger.warning(
                    'No se pudo actualizar el contacto Respond.io %s desde Odoo: %s',
                    partner.respond_io_contact_id,
                    e,
                )

    def write(self, vals):
        """Propaga cambios básicos a Respond.io si el contacto está vinculado."""
        fields_to_sync = {'name', 'email', 'phone', 'mobile'}
        needs_sync = bool(fields_to_sync.intersection(vals.keys()))

        res = super().write(vals)

        if needs_sync:
            # Después de escribir, los valores ya están actualizados.
            self._push_to_respond_io()

        return res

    # ------------------------------------------
    # Acciones de prueba Odoo -> Respond.io
    # ------------------------------------------

    def _get_test_contact_identifier(self):
        """Identificador del contacto de pruebas en Respond.io."""
        return f"id:{RESPOND_IO_TEST_CONTACT_ID}"

    def action_respond_sync_name_anuncio(self):
        """Ejemplo 1: nombre -> firstName y anuncio_origen de prueba."""
        self.ensure_one()
        identifier = self._get_test_contact_identifier()
        full_name = (self.name or '').strip()
        first_name = full_name
        last_name = ''
        if ' ' in full_name:
            parts = full_name.split(' ', 1)
            first_name, last_name = parts[0], parts[1]

        body = {
            'firstName': first_name or '',
            'lastName': last_name or None,
            'customFields': [
                {
                    'fieldId': 'anuncio_origen',
                    'value': 'Origen de prueba enviado desde Odoo',
                }
            ],
        }
        url = f"https://api.respond.io/v2/contact/{identifier}"
        self._respond_io_request('PUT', url, json=body)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Respond.io'),
                'message': _('Se actualizó firstName y anuncio_origen en Respond.io para el contacto de pruebas.'),
                'type': 'success',
                'sticky': False,
            },
        }

    def _send_respond_io_template(self, template_id, variables):
        """Helper para enviar una plantilla por el canal configurado."""
        self.ensure_one()
        ids_conf = self._get_respond_io_ids()
        body = {
            'spaceId': ids_conf['space_id'],
            'contactId': RESPOND_IO_TEST_CONTACT_ID,
            'channelId': ids_conf['channel_id'],
            'templateId': str(template_id),
            'variables': variables,
        }
        url = "https://api.respond.io/v2/messages"
        self._respond_io_request('POST', url, json=body)

    def action_send_respond_template_1(self):
        """Ejemplo 2: enviar plantilla 1 con {{1}} = nombre del contacto."""
        self.ensure_one()
        name = self.name or ''
        variables = [name]
        ids_conf = self._get_respond_io_ids()
        self._send_respond_io_template(ids_conf['template_1_id'], variables)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Respond.io'),
                'message': _('Se envió la plantilla 1 al contacto de pruebas en Respond.io.'),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_send_respond_template_2(self):
        """Ejemplo 3: enviar plantilla 2 con {{1}} = cliente, {{2}} = usuario Odoo."""
        self.ensure_one()
        customer_name = self.name or ''
        user_name = self.env.user.name or ''
        variables = [customer_name, user_name]
        ids_conf = self._get_respond_io_ids()
        self._send_respond_io_template(ids_conf['template_2_id'], variables)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Respond.io'),
                'message': _('Se envió la plantilla 2 al contacto de pruebas en Respond.io.'),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_set_respond_proyecto_interes_test(self):
        """Ejemplo 4: actualizar campo de lista proyecto_de_interes con valor estático."""
        self.ensure_one()
        identifier = self._get_test_contact_identifier()
        body = {
            'customFields': [
                {
                    'fieldId': 'proyecto_de_interes',
                    'value': 'brisas_de_las_colinas_test',
                }
            ],
        }
        url = f"https://api.respond.io/v2/contact/{identifier}"
        self._respond_io_request('PUT', url, json=body)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Respond.io'),
                'message': _('Se actualizó proyecto_de_interes en Respond.io para el contacto de pruebas.'),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_update_respond_ad_id(self):
        """Ejemplo 5: enviar el valor de x_ad_id al campo ad_id de Respond.io."""
        self.ensure_one()
        identifier = self._get_test_contact_identifier()
        ad_id_value = (self.x_ad_id or '').strip()
        if not ad_id_value:
            raise UserError(_('No hay valor en el campo Ad ID (tracking) para enviar a Respond.io.'))

        body = {
            'customFields': [
                {
                    'fieldId': 'ad_id',
                    'value': ad_id_value,
                }
            ],
        }
        url = f"https://api.respond.io/v2/contact/{identifier}"
        self._respond_io_request('PUT', url, json=body)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Respond.io'),
                'message': _('Se actualizó el campo ad_id en Respond.io con el valor de Odoo.'),
                'type': 'success',
                'sticky': False,
            },
        }

    # ------------------------------------------
    # Acción: obtener datos de un contacto
    # ------------------------------------------

    def action_get_respond_io_contact(self):
        """Acción de botón en el contacto para traer datos desde Respond.io."""
        headers = self._get_respond_io_headers()
        for partner in self:
            identifier = None
            if partner.respond_io_contact_id:
                identifier = f"id:{partner.respond_io_contact_id}"
            elif partner.email:
                identifier = f"email:{partner.email}"
            elif partner.mobile or partner.phone:
                identifier = f"phone:{partner.mobile or partner.phone}"

            if not identifier:
                raise UserError(_('No hay identificador de Respond.io (ID, email o teléfono) para consultar.'))

            url = f"https://api.respond.io/v2/contact/{identifier}"
            try:
                resp = requests.get(url, headers=headers, timeout=30)
                resp.raise_for_status()
                data = resp.json()
            except requests.RequestException as e:
                _logger.exception('Error al obtener contacto Respond.io: %s', e)
                raise UserError(_('Error al obtener el contacto desde Respond.io: %s') % str(e)) from e
            except ValueError as e:
                _logger.exception('JSON inválido de Respond.io: %s', e)
                raise UserError(_('Respuesta inválida de Respond.io.')) from e

            if not isinstance(data, dict):
                raise UserError(_('Respuesta inesperada de Respond.io.'))

            # Campos principales
            contact_id = data.get('id')
            first_name = (data.get('firstName') or '').strip()
            last_name = (data.get('lastName') or '').strip()
            email = data.get('email') or False
            phone = data.get('phone') or False
            language = data.get('language') or False
            profile_pic = data.get('profilePic') or False
            country_code = data.get('countryCode') or False
            status = data.get('status') or False
            lifecycle = data.get('lifecycle') or False
            tags = data.get('tags') or []
            assignee = data.get('assignee') or {}
            created_at = data.get('created_at')
            custom_fields = data.get('custom_fields') or []

            # Construir nombre completo si procede
            full_name = (first_name + ' ' + last_name).strip()

            vals = {}
            if contact_id and not partner.respond_io_contact_id:
                vals['respond_io_contact_id'] = str(contact_id)
            if full_name:
                vals['name'] = full_name
            if email:
                vals['email'] = email
            if phone:
                vals['mobile'] = phone

            # Campos solo-informativos de Respond.io
            vals.update({
                'respond_io_status': status,
                'respond_io_language': language,
                'respond_io_profile_pic': profile_pic,
                'respond_io_country_code': country_code,
                'respond_io_lifecycle': lifecycle,
                'respond_io_tags': ', '.join(tags) if isinstance(tags, list) else tags,
                'respond_io_assignee_name': (assignee.get('firstName') or '') + (
                    (' ' + assignee.get('lastName')) if assignee.get('lastName') else ''
                ),
                'respond_io_assignee_email': assignee.get('email'),
            })

            # created_at es un timestamp en segundos (UTC)
            if isinstance(created_at, int):
                vals['respond_io_created_at'] = datetime.utcfromtimestamp(created_at).strftime(
                    '%Y-%m-%d %H:%M:%S'
                )

            # Custom fields a texto legible
            if isinstance(custom_fields, list):
                lines = []
                for cf in custom_fields:
                    name = cf.get('name') or ''
                    value = cf.get('value')
                    if not name and value is None:
                        continue
                    lines.append(f"{name}: {value}")
                vals['respond_io_custom_fields'] = '\n'.join(lines)

            partner.write(vals)

        return True
