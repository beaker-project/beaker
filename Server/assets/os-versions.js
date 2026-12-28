// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var INSTALL_OPTIONS = ['ks_meta', 'kernel_options', 'kernel_options_post'];

var send_json = function (method, url, data) {
    return $.ajax({
        url: url,
        type: method,
        contentType: 'application/json',
        data: JSON.stringify(data),
        dataType: 'json',
    });
};

window.OSVersions = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var EditModal = Backbone.View.extend({
    tagName: 'div',
    className: 'modal',
    events: {
        'submit form': 'submit',
        'hidden': 'remove',
    },
    submit: function (evt) {
        evt.preventDefault();
        this.$('.sync-status').empty();
        this.$('.modal-footer button').button('loading');
        this.save()
            .done(_.bind(this.save_success, this))
            .fail(_.bind(this.save_error, this));
    },
    save_success: function () {
        this.$el.modal('hide');
        this.model.collection.fetch();
    },
    save_error: function (xhr) {
        this.$('.sync-status').append(alert_for_xhr(xhr));
        this.$('.modal-footer button').button('reset');
    },
});

var OSVersionModal = EditModal.extend({
    template: JST['os-version-edit'],
    initialize: function (options) {
        this.$el.html(this.template(_.extend({all_arches: options.arches},
                                             this.model.attributes)));
        this.$el.modal();
    },
    save: function () {
        var arches = this.$('[name=arches]:checked').map(function () {
            return this.value;
        }).get();
        return this.model.save({arches: arches}, {patch: true, wait: true});
    },
});

var OSMajorModal = EditModal.extend({
    template: JST['os-major-edit'],
    install_options_template: JST['os-major-install-options'],
    initialize: function () {
        this.url = beaker_url_prefix + 'os-majors/'
                + encodeURIComponent(this.model.get('osmajor'));
        this.$el.html(this.template(this.model.attributes));
        this.$el.modal();
        this.$('[name=alias]').focus();
        $.when($.getJSON(this.url), $.getJSON(this.url + '/install-options'))
            .done(_.bind(function (osmajor, install_options) {
                this.render_install_options(osmajor[0].arches, install_options[0].entries);
            }, this))
            .fail(_.bind(this.load_error, this));
    },
    render_install_options: function (arches, entries) {
        var existing = {};
        _.each(entries, function (entry) { existing[entry.arch || ''] = entry; });
        var all_arches = _.union([''], _.union(arches, _.keys(existing)).sort());
        this.$('.install-options').html(this.install_options_template({
            entries: _.map(all_arches, function (arch) {
                return _.extend({arch: arch, ks_meta: '', kernel_options: '',
                                 kernel_options_post: ''}, _.omit(existing[arch], 'arch'));
            }),
        }));
        this.$('button[type=submit]').prop('disabled', false);
    },
    load_error: function (xhr) {
        this.$('.install-options').empty();
        this.$('.sync-status').append(alert_for_xhr(xhr));
    },
    install_options: function () {
        var entries = this.$('fieldset').map(function () {
            var $fieldset = $(this), entry = {arch: $fieldset.data('arch') || null};
            _.each(INSTALL_OPTIONS, function (name) {
                entry[name] = $fieldset.find('[name=' + name + ']').val();
            });
            return entry;
        }).get();
        return _.filter(entries, function (entry) {
            return _.any(INSTALL_OPTIONS, function (name) { return entry[name]; });
        });
    },
    save: function () {
        var url = this.url, entries = this.install_options();
        return send_json('PATCH', url, {alias: this.$('[name=alias]').val() || null})
            .then(function () {
                return send_json('PUT', url + '/install-options', {entries: entries});
            });
    },
});

var edit_cell = function (modal_type, modal_options) {
    return Backgrid.StringCell.extend({
        events: {
            'click a': 'edit',
        },
        render: function () {
            this.$el.empty().append($('<a href="#"/>')
                .text(this.model.get(this.column.get('name'))));
            return this;
        },
        edit: function (evt) {
            evt.preventDefault();
            new modal_type(_.extend({model: this.model}, modal_options));
        },
    });
};

var ArchesCell = Backgrid.Cell.extend({
    className: 'arches-cell',
    render: function () {
        this.$el.text(this.model.get('arches').join(' '));
        return this;
    },
});

window.OSVersionsView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'os-versions';
        options.columns = [
            {name: 'osmajor', label: 'OS Major', editable: false,
             cell: options.can_edit ? edit_cell(OSMajorModal) : 'string'},
            {name: 'alias', label: 'Alias', cell: 'string', editable: false},
            {name: 'osminor', label: 'OS Minor', editable: false,
             cell: options.can_edit ? edit_cell(OSVersionModal, {arches: options.arches}) : 'string'},
            {name: 'arches', label: 'Arches', cell: ArchesCell, editable: false, sortable: false},
        ];
        options.query_builder_columns = _.reject(options.columns, function (column) {
            return column.name == 'arches';
        });
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
