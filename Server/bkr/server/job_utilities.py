
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


class Utility:

    @classmethod
    def update_retention_tag_and_product(cls, job, retentiontag, product):
        if retentiontag.requires_product() != bool(product):
            return {'success': False,
                    'msg': 'Incompatible product and tags'}
        job.retention_tag = retentiontag
        job.product = product
        return {'success':True}

    @classmethod
    def update_retention_tag(cls, job, retentiontag):
        """
        performs logic needed to determine if changing a retention_tag is valid, returns an
        error fit for displaying in widget
        """
        the_product = job.product
        new_retentiontag = retentiontag

        if new_retentiontag.requires_product() != bool(the_product):
            return {'success': False,
                    'msg': 'Incompatible product and tags'}
        job.retention_tag = new_retentiontag
        return {'success': True}

    @classmethod
    def update_product(cls, job, product):
        """
        performs logic needed to determine if changing a retention_tag is valid, returns an
        error fit for displaying in widget
        """
        retentiontag = job.retention_tag
        if not retentiontag.requires_product() and product is not None:
            return {'success': False,
                    'msg': 'Current retention tag does not support a product'}
        if retentiontag.requires_product() and product is None:
            return {'success': False,
                    'msg': 'Current retention tag requires a product'}
        job.product = product
        return {'success': True}
