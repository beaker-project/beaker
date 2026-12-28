// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var RetentionTag = Backbone.Model.extend({
    idAttribute: 'tag',
    isNew: function () {
        return _.isUndefined(this.id);
    },
});

window.RetentionTags = BeakerPageableCollection.extend({
    model: RetentionTag,
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

window.RetentionTagModal = Backbone.View.extend({
    tagName: 'div',
    className: 'modal',
    template: JST['retention-tag-edit'],
    events: {
        'submit form': 'submit',
        'hidden': 'remove',
    },
    initialize: function () {
        this.model = this.model || new RetentionTag({}, {collection: this.collection});
        this.render();
        this.$el.modal();
        this.$('[name=tag]').focus();
    },
    render: function () {
        this.$el.html(this.template({
            title: this.model.isNew() ? 'New Retention Tag' : 'Edit Retention Tag',
        }));
        var is_default = !!this.model.get('default');
        this.$('[name=tag]').val(this.model.get('tag'));
        this.$('[name=expire_in_days]').val(this.model.get('expire_in_days') || 0);
        this.$('[name=needs_product]').prop('checked', !!this.model.get('needs_product'));
        this.$('[name=default]').prop({checked: is_default, disabled: is_default});
    },
    submit: function (evt) {
        evt.preventDefault();
        this.$('.sync-status').empty();
        this.$('.modal-footer button').button('loading');
        var attributes = {
            'default': this.$('[name=default]').prop('checked'),
            expire_in_days: parseInt(this.$('[name=expire_in_days]').val(), 10),
            needs_product: this.$('[name=needs_product]').prop('checked'),
        };
        var tag = this.$('[name=tag]').val();
        if (tag != this.model.get('tag'))
            attributes['tag'] = tag;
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

var TagCell = Backgrid.StringCell.extend({
    className: 'retention-tag-cell',
    template: _.template('<a href="#"><%- tag %></a>'),
    events: {
        'click a': 'edit',
    },
    render: function () {
        this.$el.html(this.template(this.model.attributes));
        return this;
    },
    edit: function (evt) {
        evt.preventDefault();
        new RetentionTagModal({model: this.model, collection: this.model.collection});
    },
});

var TagDeleteCell = Backgrid.Cell.extend({
    className: 'retention-tag-delete-cell',
    template: JST['retention-tag-delete'],
    events: {
        'click button': 'delete_tag',
    },
    render: function () {
        this.$el.empty();
        if (!this.model.get('default'))
            this.$el.html(this.template());
        return this;
    },
    delete_tag: function () {
        var model = this.model, collection = model.collection, $btn = this.$('button');
        $btn.button('loading');
        bootbox.confirm_as_promise('<p>Are you sure you want to delete '
                + _.escape(model.get('tag')) + '?</p>')
            .fail(function () { $btn.button('reset'); })
            .done(function () {
                model.destroy({wait: true})
                    .done(function () { collection.fetch(); })
                    .fail(function (xhr) {
                        $btn.button('reset');
                        growl_for_xhr(xhr, 'Error deleting retention tag');
                    });
            });
    },
});

window.RetentionTagsView = BeakerGrid.extend({
    initialize: function (options) {
        var can_edit = !!options.add_view_type;
        options.collection = this.model;
        options.name = 'retention-tags';
        options.columns = [
            {name: 'tag', label: 'Tag', cell: can_edit ? TagCell : 'string', editable: false},
            {name: 'default', label: 'Default', cell: BackgridBooleanYesCell, editable: false},
            {name: 'expire_in_days', label: 'Expire In Days', cell: 'integer', editable: false},
            {name: 'needs_product', label: 'Needs Product', cell: BackgridBooleanYesCell, editable: false},
        ];
        options.query_builder_columns = options.columns.slice();
        if (can_edit)
            options.columns.push({name: 'delete', label: '', cell: TagDeleteCell,
                                  editable: false, sortable: false});
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
