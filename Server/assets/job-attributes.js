
// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var choice_dialog = function (options) {
    var $message = $('<div/>').append($('<p/>').text(options.message), options.$choices);
    bootbox.dialog({
        title: options.title,
        message: $message,
        closeButton: false,
        buttons: {
            cancel: {label: 'Cancel', className: 'btn', callback: options.cancel},
            save: {label: options.button, className: 'btn-primary', callback: options.save},
        },
    });
};

/** Edits a job in place on the old job page. */
window.JobAttributesView = Backbone.View.extend({
    events: {
        'click .edit-whiteboard': 'edit_whiteboard',
        'submit #job_whiteboard_form': 'save_whiteboard',
        'change #job_retentiontag': 'retention_tag_changed',
        'change #job_product': 'product_changed',
        'change .recipeset-priority': 'priority_changed',
        'click .set-all-priorities': 'set_all_priorities',
        'change .ackpanel input': 'response_changed',
    },
    initialize: function () {
        this.$tag = this.$('#job_retentiontag');
        this.$product = this.$('#job_product');
        this.saved = {retention_tag: this.$tag.val(), product: this.$product.val()};
        this.$('.recipeset-priority').each(function () {
            $(this).data('saved', $(this).val());
        });
    },
    save: function ($field, url, attributes, success, failure) {
        $field.nextAll('.save-status').remove();
        var $status = $('<div class="save-status"><i class="fa fa-spinner fa-spin"></i></div>')
            .insertAfter($field);
        return $.ajax({
            url: url,
            type: 'PATCH',
            contentType: 'application/json',
            data: JSON.stringify(attributes),
        }).done(function () {
            $status.addClass('text-success').text(success).delay(2000).fadeOut(1000);
        }).fail(function (xhr) {
            $status.empty().append(alert_for_xhr(xhr, failure));
        });
    },
    save_job: function ($field, attributes, success, failure) {
        return this.save($field, _.result(this.model, 'url'), attributes, success, failure);
    },
    save_recipeset: function ($field, id, attributes, success, failure) {
        return this.save($field, _.result(new RecipeSet({id: id}), 'url'), attributes,
            success, failure);
    },
    edit_whiteboard: function (evt) {
        evt.preventDefault();
        this.$('#job_whiteboard_form').show();
        $(evt.currentTarget).parent().hide();
    },
    save_whiteboard: function (evt) {
        evt.preventDefault();
        var $form = $(evt.currentTarget);
        this.save_job($form.find('button'), {whiteboard: $form.find('[name=whiteboard]').val()},
            'Whiteboard has been updated', 'Unable to update whiteboard');
    },
    tag_needs_product: function () {
        return this.$tag.find('option:selected').data('needs-product');
    },
    restore: function () {
        this.$tag.val(this.saved.retention_tag);
        this.$product.val(this.saved.product);
    },
    save_tag_and_product: function ($field, name) {
        var view = this;
        var saved = {retention_tag: this.$tag.val(), product: this.$product.val()};
        var attributes = {retention_tag: saved.retention_tag, product: saved.product || null};
        this.save_job($field, attributes, name + ' has been updated', 'Unable to update ' + name)
            .done(function () { view.saved = saved; })
            .fail(_.bind(this.restore, this));
    },
    retention_tag_changed: function () {
        var save = _.bind(this.save_tag_and_product, this, this.$tag, 'Tag');
        var $product = this.$product;
        if (this.tag_needs_product() == ($product.val() != '')) {
            save();
        } else if (this.tag_needs_product()) {
            var $choices = $('<select class="input-block-level"/>')
                .append($product.find('option').not('[value=""]').clone());
            choice_dialog({
                title: 'Select Product',
                message: 'This tag requires a product, please choose one',
                $choices: $choices,
                button: 'Select',
                cancel: _.bind(this.restore, this),
                save: function () {
                    $product.val($choices.val());
                    save();
                },
            });
        } else {
            choice_dialog({
                title: 'Clear Product',
                message: 'This tag is not compatible with having a product, ' +
                    'would you like to clear your product?',
                button: 'Clear product',
                cancel: _.bind(this.restore, this),
                save: function () {
                    $product.val('');
                    save();
                },
            });
        }
    },
    product_changed: function () {
        var save = _.bind(this.save_tag_and_product, this, this.$product, 'Product');
        var $tag = this.$tag;
        var has_product = this.$product.val() != '';
        if (this.tag_needs_product() == has_product) {
            save();
            return;
        }
        var $choices = $('<select/>').append(
            $tag.find('option[data-needs-product=' + has_product + ']').clone());
        choice_dialog({
            title: 'Change Tag',
            message: 'This product requires that you select one of the following tags:',
            $choices: $choices,
            button: 'Save product',
            cancel: _.bind(this.restore, this),
            save: function () {
                $tag.val($choices.val());
                save();
            },
        });
    },
    save_priority: function ($select, priority) {
        this.save_recipeset($select, $select.data('recipeset-id'), {priority: priority},
                'Priority has been updated', 'Unable to update priority')
            .done(function () { $select.val(priority).data('saved', priority); })
            .fail(function () { $select.val($select.data('saved')); });
    },
    priority_changed: function (evt) {
        var $select = $(evt.currentTarget);
        this.save_priority($select, $select.val());
    },
    set_all_priorities: function (evt) {
        evt.preventDefault();
        var view = this, priority = $(evt.currentTarget).data('priority');
        this.$('.recipeset-priority').each(function () {
            view.save_priority($(this), priority);
        });
    },
    response_changed: function (evt) {
        var $panel = $(evt.currentTarget).closest('.ackpanel');
        var waived = $(evt.currentTarget).val() == 'nak';
        this.save_recipeset($panel, $panel.data('recipeset-id'), {waived: waived},
                'Success', 'Unable to update response')
            .fail(function () {
                $panel.find('input[value=' + (waived ? 'ack' : 'nak') + ']').prop('checked', true);
            });
    },
});

})();
