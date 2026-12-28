// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.DistroTreeLabControllers = Backbone.View.extend({
    template: JST['distro-tree-lab-controllers'],
    events: {
        'submit .add-location': 'add',
        'click .remove-location': 'remove_location',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.lab_controllers = options.lab_controllers;
        this.listenTo(this.model, 'change:lab_controllers', this.render);
        this.render();
    },
    render: function () {
        this.$el.html(this.template({
            locations: this.model.get('lab_controllers'),
            lab_controllers: this.lab_controllers,
            can_edit: this.can_edit,
        }));
        return this;
    },
    add: function (evt) {
        evt.preventDefault();
        var model = this.model;
        var $form = $(evt.currentTarget);
        $form.find('.alert').remove();
        $form.find('[type=submit]').button('loading');
        $.ajax({
            url: _.result(model, 'url') + '/lab-controllers/',
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify({
                lab_controller: $form.find('[name=lab_controller]').val(),
                url: $form.find('[name=url]').val(),
            }),
            dataType: 'text',
        }).then(function () { return model.fetch(); })
            .always(function () { $form.find('[type=submit]').button('reset'); })
            .fail(function (xhr) { $form.append(alert_for_xhr(xhr)); });
    },
    remove_location: function (evt) {
        var model = this.model;
        var $button = $(evt.currentTarget);
        bootbox.confirm_as_promise('<p>Are you sure you want to remove this URL?</p>')
            .then(function () {
                $button.button('loading');
                return $.ajax({
                    url: _.result(model, 'url') + '/lab-controllers/' + $button.data('id'),
                    type: 'DELETE',
                    dataType: 'text',
                });
            })
            .then(function () { return model.fetch(); })
            .fail(function (xhr) {
                $button.button('reset');
                if (!_.isEmpty(xhr))
                    growl_for_xhr(xhr, 'Failed to remove URL');
            });
    },
});

window.DistroTreeInstallOptions = Backbone.View.extend({
    template: JST['distro-tree-install-options'],
    labels: {
        ks_meta: 'Kickstart Metadata',
        kernel_options: 'Kernel Options',
        kernel_options_post: 'Kernel Options Post',
    },
    events: {
        'click .edit': 'edit',
        'click .cancel': 'render',
        'submit form': 'save',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.render();
    },
    render: function () {
        this.show(false);
        return this;
    },
    show: function (editing) {
        var model = this.model;
        this.$el.html(this.template({
            options: _.map(this.labels, function (label, name) {
                return {name: name, label: label, value: model.get(name) || ''};
            }),
            can_edit: this.can_edit,
            editing: editing,
        }));
    },
    edit: function () {
        this.show(true);
    },
    save: function (evt) {
        evt.preventDefault();
        var $form = $(evt.currentTarget);
        $form.find('.alert').remove();
        $form.find('[type=submit]').button('loading');
        var changes = _.object(_.map(_.keys(this.labels), function (name) {
            return [name, $form.find('[name=' + name + ']').val()];
        }));
        this.model.save(changes, {patch: true, wait: true})
            .done(_.bind(this.render, this))
            .fail(function (xhr) {
                $form.find('[type=submit]').button('reset');
                $form.append(alert_for_xhr(xhr));
            });
    },
});

window.DistroTreeYumConfigs = Backbone.View.extend({
    template: JST['distro-tree-yum-configs'],
    initialize: function (options) {
        this.filename = options.filename;
        this.listenTo(this.model, 'change:lab_controllers', this.render);
        this.render();
    },
    render: function () {
        this.$el.html(this.template({
            id: this.model.get('id'),
            filename: this.filename,
            lab_controllers: _.uniq(_.pluck(this.model.get('lab_controllers'), 'lab_controller')),
        }));
        return this;
    },
});

})();
