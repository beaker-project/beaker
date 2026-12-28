// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.SystemInstallOptions = Backbone.Collection.extend({
    initialize: function (models, options) {
        this.system = options.system;
    },
    url: function () {
        return _.result(this.system, 'url') + 'install-options/';
    },
    url_for: function (level) {
        return _.result(this, 'url') + _.map(level, encodeURIComponent).join('/');
    },
    parse: function (response) {
        return response.entries;
    },
});

var get_level = function (entry) {
    return _.reject([entry.arch, entry.osmajor, entry.osminor], _.isNull);
};

window.SystemInstallOptionsView = Backbone.View.extend({
    template: JST['system-install-options'],
    labels: {
        ks_meta: 'Kickstart Metadata',
        kernel_options: 'Kernel Options',
        kernel_options_post: 'Kernel Options Post',
    },
    events: {
        'change [name=osmajor]': 'render_osminors',
        'submit form': 'save',
        'click .delete-install-options': 'delete_options',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.arches = options.arches;
        this.families = options.families;
        this.listenTo(this.collection, 'reset', this.render);
        this.render();
    },
    render: function () {
        this.$el.html(this.template({
            can_edit: this.can_edit,
            arches: this.arches,
            families: this.families,
            labels: this.labels,
            entries: this.collection.map(function (model) {
                return _.extend({depth: get_level(model.attributes).length - 1},
                                model.attributes);
            }),
        }));
        return this;
    },
    render_osminors: function () {
        var family = this.families[this.$('[name=osmajor]').prop('selectedIndex') - 1];
        var $osminor = this.$('[name=osminor]');
        $osminor.find('option:not(:first)').remove();
        _.each(family && family.osminors, function (osminor) {
            $('<option/>').val(osminor).text(osminor).appendTo($osminor);
        });
    },
    save: function (evt) {
        evt.preventDefault();
        var collection = this.collection;
        var $form = $(evt.currentTarget);
        $form.find('.alert').remove();
        var options = _.object(_.map(_.keys(this.labels), function (name) {
            return [name, $form.find('[name=' + name + ']').val()];
        }));
        if (!_.some(options)) {
            $('<div class="alert alert-error"/>').text('No install options given').appendTo($form);
            return;
        }
        var level = _.compact(_.map(['arch', 'osmajor', 'osminor'], function (name) {
            return $form.find('[name=' + name + ']').val();
        }));
        $form.find('[type=submit]').button('loading');
        $.ajax({
            url: collection.url_for(level),
            type: 'PUT',
            contentType: 'application/json',
            data: JSON.stringify(options),
            dataType: 'json',
        }).then(function () { return collection.fetch({reset: true}); })
            .fail(function (xhr) {
                $form.find('[type=submit]').button('reset');
                $form.append(alert_for_xhr(xhr));
            });
    },
    delete_options: function (evt) {
        var collection = this.collection;
        var $button = $(evt.currentTarget);
        var level = get_level(collection.at($button.data('index')).attributes);
        bootbox.confirm_as_promise('<p>Are you sure you want to delete the install options for ' +
                _.escape(level.join(' ')) + '?</p>')
            .then(function () {
                $button.button('loading');
                return $.ajax({
                    url: collection.url_for(level),
                    type: 'DELETE',
                    dataType: 'text',
                });
            })
            .then(function () { return collection.fetch({reset: true}); })
            .fail(function (xhr) {
                $button.button('reset');
                if (!_.isEmpty(xhr))
                    growl_for_xhr(xhr, 'Failed to delete install options');
            });
    },
});

})();
