// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var KeyType = Backbone.Model.extend({
    idAttribute: 'key_name',
    isNew: function () {
        return _.isUndefined(this.id);
    },
});

window.KeyTypes = BeakerPageableCollection.extend({
    model: KeyType,
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

window.KeyTypeModal = Backbone.View.extend({
    tagName: 'div',
    className: 'modal',
    template: JST['key-type-edit'],
    events: {
        'submit form': 'submit',
        'hidden': 'remove',
    },
    initialize: function () {
        this.model = this.model || new KeyType({}, {collection: this.collection});
        this.render();
        this.$el.modal();
        this.$('[name=key_name]').focus();
    },
    render: function () {
        this.$el.html(this.template({
            title: this.model.isNew() ? 'New Key Type' : 'Edit Key Type',
        }));
        this.$('[name=key_name]').val(this.model.get('key_name'));
        this.$('[name=numeric]').prop('checked', !!this.model.get('numeric'));
    },
    submit: function (evt) {
        evt.preventDefault();
        this.$('.sync-status').empty();
        this.$('.modal-footer button').button('loading');
        var attributes = {numeric: this.$('[name=numeric]').prop('checked')};
        var key_name = this.$('[name=key_name]').val();
        if (key_name != this.model.get('key_name'))
            attributes['key_name'] = key_name;
        this.model.save(attributes, {patch: !this.model.isNew(), wait: true})
            .done(_.bind(this.save_success, this))
            .fail(_.bind(this.save_error, this));
    },
    save_success: function () {
        this.$el.modal('hide');
        this.collection.fetch();
    },
    save_error: function (xhr) {
        this.$('.sync-status').append(alert_for_xhr(xhr));
        this.$('.modal-footer button').button('reset');
    },
});

var KeyNameCell = Backgrid.StringCell.extend({
    className: 'key-name-cell',
    template: _.template('<a href="#"><%- key_name %></a>'),
    events: {
        'click a': 'edit',
    },
    render: function () {
        this.$el.html(this.template(this.model.attributes));
        return this;
    },
    edit: function (evt) {
        evt.preventDefault();
        new KeyTypeModal({model: this.model, collection: this.model.collection});
    },
});

var KeyRemoveCell = Backgrid.Cell.extend({
    className: 'key-remove-cell',
    template: JST['key-type-remove'],
    events: {
        'click button': 'remove_key_type',
    },
    render: function () {
        this.$el.html(this.template());
        return this;
    },
    remove_key_type: function () {
        var model = this.model, collection = model.collection, $btn = this.$('button');
        $btn.button('loading');
        bootbox.confirm_as_promise('<p>Are you sure you want to remove '
                + _.escape(model.get('key_name')) + '?</p>'
                + '<p>Its values will be removed from all systems.</p>')
            .fail(function () { $btn.button('reset'); })
            .done(function () {
                model.destroy({wait: true})
                    .done(function () { collection.fetch(); })
                    .fail(function (xhr) {
                        $btn.button('reset');
                        growl_for_xhr(xhr, 'Error removing key type');
                    });
            });
    },
});

window.KeyTypesView = BeakerGrid.extend({
    initialize: function (options) {
        var can_edit = !!options.add_view_type;
        options.collection = this.model;
        options.name = 'key-types';
        options.columns = [
            {name: 'key_name', label: 'Key', cell: can_edit ? KeyNameCell : 'string', editable: false},
            {name: 'numeric', label: 'Numeric', cell: BackgridBooleanYesCell, editable: false},
        ];
        options.query_builder_columns = options.columns.slice();
        if (can_edit)
            options.columns.push({name: 'remove', label: '', cell: KeyRemoveCell,
                                  editable: false, sortable: false});
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
