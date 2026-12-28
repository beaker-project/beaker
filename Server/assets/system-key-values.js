// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.
;(function () {

window.SystemKeyValues = Backbone.Collection.extend({
    initialize: function (models, options) {
        this.system = options.system;
    },
    url: function () {
        return _.result(this.system, 'url') + 'key-values/';
    },
    parse: function (response) {
        return response.entries;
    },
});

window.SystemKeyValuesView = Backbone.View.extend({
    template: JST['system-key-values'],
    events: {
        'submit form': 'add',
        'click .delete-key-value': 'delete_key_value',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.listenTo(this.collection, 'reset', this.render);
        this.render();
    },
    render: function () {
        this.$el.html(this.template({
            key_values: this.collection.toJSON(),
            can_edit: this.can_edit,
        }));
        return this;
    },
    add: function (evt) {
        evt.preventDefault();
        var collection = this.collection;
        var $form = $(evt.currentTarget);
        $form.find('.alert').remove();
        $form.find('[type=submit]').button('loading');
        $.ajax({
            url: _.result(collection, 'url'),
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify({
                key_name: $form.find('[name=key_name]').val(),
                key_value: $form.find('[name=key_value]').val(),
            }),
            dataType: 'json',
        }).then(function () { return collection.fetch({reset: true}); })
            .fail(function (xhr) {
                $form.find('[type=submit]').button('reset');
                $form.append(alert_for_xhr(xhr));
            });
    },
    delete_key_value: function (evt) {
        var collection = this.collection;
        var $button = $(evt.currentTarget);
        var key_value = collection.get($button.data('id'));
        var name = _.escape(key_value.get('key_name') + '/' + key_value.get('key_value'));
        bootbox.confirm_as_promise('<p>Are you sure you want to delete ' + name + '?</p>')
            .then(function () {
                $button.button('loading');
                return $.ajax({
                    url: _.result(collection, 'url') + key_value.id,
                    type: 'DELETE',
                    dataType: 'text',
                });
            })
            .then(function () {
                $.bootstrapGrowl('<h4>Key deleted</h4> ' + name, {type: 'success'});
                return collection.fetch({reset: true});
            })
            .fail(function (xhr) {
                $button.button('reset');
                if (!_.isEmpty(xhr))
                    growl_for_xhr(xhr, 'Failed to delete key');
            });
    },
});

})();
