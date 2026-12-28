// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var INPUT_FORMAT = 'YYYY-MM-DD HH:mm';
var PAST_VALUES_SHOWN = 5;

var format_time = function (value) {
    return moment(value).format('YYYY-MM-DD HH:mm:ss Z');
};

var Setting = Backbone.Model.extend({
    idAttribute: 'name',
});

window.Settings = BeakerPageableCollection.extend({
    model: Setting,
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var SettingValues = Backbone.Collection.extend({
    initialize: function (attributes, options) {
        this.url = options.setting.url() + '/values';
    },
    parse: function (response) {
        return response.entries;
    },
});

var SettingModal = Backbone.View.extend({
    tagName: 'div',
    className: 'modal',
    template: JST['setting-edit'],
    values_template: JST['setting-values'],
    events: {
        'submit form': 'submit',
        'click .delete-value': 'delete_value',
        'hidden': 'remove',
    },
    initialize: function () {
        this.values = new SettingValues([], {setting: this.model});
        this.render();
        this.$el.modal();
        this.$('[name=value]').focus();
        this.fetch_values();
    },
    render: function () {
        this.$el.html(this.template(this.model.attributes));
        this.$('[name=value]').val(this.model.get('current_value'));
    },
    fetch_values: function () {
        this.values.fetch({data: {page_size: 500}})
            .done(_.bind(this.render_values, this))
            .fail(_.bind(this.show_error, this));
    },
    render_values: function () {
        var now = moment();
        var is_future = function (value) {
            return moment(value.valid_from_at).isAfter(now);
        };
        var values = this.values.toJSON();
        var past = _.reject(values, is_future);
        this.$('.setting-values').html(this.values_template({
            values: _.filter(values, is_future).concat(_.first(past, PAST_VALUES_SHOWN)),
            can_delete: is_future,
            readonly: this.model.get('readonly'),
            format_time: format_time,
        }));
    },
    submit: function (evt) {
        evt.preventDefault();
        this.$('.sync-status').empty();
        var value = this.$('[name=value]').val();
        var attributes = {value: this.model.get('numeric') ? parseInt(value, 10) : value};
        var valid_from = $.trim(this.$('[name=valid_from]').val());
        if (valid_from) {
            var parsed = moment(valid_from, INPUT_FORMAT, true);
            if (!parsed.isValid()) {
                this.$('.sync-status').append($('<div class="alert alert-error"/>')
                    .text('Invalid date and time, use: YYYY-MM-DD HH:MM'));
                return;
            }
            attributes['valid_from_at'] = parsed.toISOString();
        }
        this.$('.modal-footer button').button('loading');
        this.values.create(attributes, {
            wait: true,
            success: _.bind(this.save_success, this),
            error: _.bind(function (model, xhr) { this.show_error(xhr); }, this),
        });
    },
    save_success: function () {
        this.$el.modal('hide');
        this.model.collection.fetch();
    },
    delete_value: function (evt) {
        this.$('.sync-status').empty();
        $(evt.currentTarget).button('loading');
        this.values.get($(evt.currentTarget).data('id')).destroy({wait: true})
            .done(_.bind(this.delete_success, this))
            .fail(_.bind(this.show_error, this));
    },
    delete_success: function () {
        this.render_values();
        this.model.collection.fetch();
    },
    show_error: function (xhr) {
        this.$('.sync-status').append(alert_for_xhr(xhr));
        this.$('button').button('reset');
    },
});

var SettingNameCell = Backgrid.StringCell.extend({
    className: 'setting-name-cell',
    template: _.template('<a href="#"><%- name %></a>'),
    events: {
        'click a': 'edit',
    },
    render: function () {
        this.$el.html(this.template(this.model.attributes));
        return this;
    },
    edit: function (evt) {
        evt.preventDefault();
        new SettingModal({model: this.model});
    },
});

var SettingNextValueCell = Backgrid.Cell.extend({
    className: 'setting-next-value-cell',
    render: function () {
        var next_value = this.model.get('next_value');
        this.$el.empty();
        if (next_value)
            this.$el.text('"' + next_value.value + '" from '
                    + format_time(next_value.valid_from_at));
        return this;
    },
});

var SettingClearCell = Backgrid.Cell.extend({
    className: 'setting-clear-cell',
    template: JST['setting-clear'],
    events: {
        'click button': 'clear',
    },
    render: function () {
        this.$el.empty();
        if (!this.model.get('readonly') && this.model.get('current_value') !== null)
            this.$el.html(this.template());
        return this;
    },
    clear: function () {
        var model = this.model, $btn = this.$('button');
        $btn.button('loading');
        bootbox.confirm_as_promise('<p>Are you sure you want to clear the current value of '
                + _.escape(model.get('name')) + '?</p>')
            .fail(function () { $btn.button('reset'); })
            .done(function () {
                new SettingValues([], {setting: model}).create({value: null}, {
                    wait: true,
                    success: function () { model.collection.fetch(); },
                    error: function (value, xhr) {
                        $btn.button('reset');
                        growl_for_xhr(xhr, 'Error clearing setting');
                    },
                });
            });
    },
});

window.SettingsView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'settings';
        options.columns = [
            {name: 'name', label: 'Setting', cell: SettingNameCell, editable: false},
            {name: 'description', label: 'Description', cell: 'string', editable: false},
            {name: 'current_value', label: 'Current Value', cell: 'string', editable: false, sortable: false},
            {name: 'next_value', label: 'Next Value', cell: SettingNextValueCell, editable: false, sortable: false},
            {name: 'clear', label: '', cell: SettingClearCell, editable: false, sortable: false},
        ];
        options.query_builder_columns = [
            {name: 'name', label: 'Setting'},
            {name: 'description', label: 'Description'},
        ];
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
