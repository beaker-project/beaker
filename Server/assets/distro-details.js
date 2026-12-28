// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.DistroTagsEditor = Backbone.View.extend({
    template: JST['distro-tags-editor'],
    events: {
        'submit .add-tag': 'add',
        'click .remove-tag': 'remove_tag',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.listenTo(this.model, 'change:tags', this.render);
        this.render();
    },
    render: function () {
        this.$el.html(this.template({tags: this.model.get('tags'), can_edit: this.can_edit}));
        this.$('[name=tag]').beaker_typeahead('distro-tag');
        return this;
    },
    add: function (evt) {
        evt.preventDefault();
        var model = this.model;
        var $form = $(evt.currentTarget);
        $form.find('.alert').remove();
        $form.find('button').button('loading');
        $.ajax({
            url: _.result(model, 'url') + '/tags/',
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify({tag: $form.find('[name=tag]').val()}),
            dataType: 'text',
        }).then(function () { return model.fetch(); })
            .always(function () { $form.find('button').button('reset'); })
            .fail(function (xhr) { $form.append(alert_for_xhr(xhr)); });
    },
    remove_tag: function (evt) {
        var model = this.model;
        var $button = $(evt.currentTarget);
        var tag = String($button.data('tag'));
        bootbox.confirm_as_promise('<p>Are you sure you want to remove this tag?</p>')
            .then(function () {
                $button.button('loading');
                return $.ajax({
                    url: _.result(model, 'url') + '/tags/' + encodeURIComponent(tag),
                    type: 'DELETE',
                    dataType: 'text',
                });
            })
            .then(function () { return model.fetch(); })
            .fail(function (xhr) {
                $button.button('reset');
                if (!_.isEmpty(xhr))
                    growl_for_xhr(xhr, 'Failed to remove tag');
            });
    },
});

var link = function (path, text) {
    return $('<a/>').attr('href', beaker_url_prefix + path).text(text);
};

var ExecutedTaskCell = Backgrid.StringCell.extend({
    className: 'executed-task-cell',
    render: function () {
        var name = this.model.get('name');
        var id = this.model.get('task_id');
        this.$el.empty().append(id ? link('tasks/' + id, name) : document.createTextNode(name));
        return this;
    },
});

var ExecutedTaskSystemCell = Backgrid.StringCell.extend({
    className: 'system-cell',
    render: function () {
        var fqdn = this.model.get('system') || '';
        this.$el.empty().append(this.model.get('system_type') == 'system' ?
            link('view/' + encodeURIComponent(fqdn), fqdn) : document.createTextNode(fqdn));
        return this;
    },
});

var DistroTreeIdCell = Backgrid.Cell.extend({
    className: 'distro-tree-cell',
    render: function () {
        this.$el.empty().append(link('distrotrees/' + this.model.get('distro_tree_id'),
            (this.model.get('variant') || '') + ' ' + this.model.get('arch')));
        return this;
    },
});

window.DistroExecutedTasksView = BeakerGrid.extend({
    initialize: function (options) {
        var distro_url = _.result(this.model, 'url');
        options.collection = new (BeakerPageableCollection.extend({
            url: distro_url + '/executed-tasks/',
        }))();
        options.name = 'executed tasks';
        options.columns = [
            {name: 't_id', label: 'Run ID', cell: BackgridRecipeTaskIdCell, editable: false},
            {name: 'name', label: 'Task', cell: ExecutedTaskCell, editable: false},
            {name: 'version', label: 'Version', cell: 'string', editable: false},
            {name: 'distro_tree_id', label: 'Distro Tree', cell: DistroTreeIdCell, editable: false, sortable: false},
            {name: 'system', label: 'System', cell: ExecutedTaskSystemCell, editable: false},
            {name: 'started_at', label: 'Start Time', cell: BackgridDateTimeCell, editable: false},
            {name: 'finished_at', label: 'Finish Time', cell: BackgridDateTimeCell, editable: false},
            {name: 'status', label: 'Status', cell: BackgridStatusCell, editable: false},
            {name: 'result', label: 'Result', cell: BackgridResultCell, editable: false},
        ];
        options.query_builder_columns = [
            {name: 'name', label: 'Task'},
            {name: 'version', label: 'Version'},
            {name: 'variant', label: 'Variant'},
            {name: 'arch', label: 'Arch'},
            {name: 'system', label: 'System'},
            {name: 'whiteboard', label: 'Recipe Whiteboard'},
            {name: 'started_at', label: 'Start Time', cell: BackgridDateTimeCell},
            {name: 'finished_at', label: 'Finish Time', cell: BackgridDateTimeCell},
            {name: 'status', label: 'Status'},
            {name: 'result', label: 'Result'},
        ];
        BeakerGrid.prototype.initialize.apply(this, arguments);
        this.collection.fetch({reset: true});
    },
});

})();
