// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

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
        var id = this.model.get('distro_tree_id');
        this.$el.empty().append(id && link('distrotrees/' + id, _.compact([
            this.model.get('distro'), this.model.get('variant'), this.model.get('arch'),
        ]).join(' ')));
        return this;
    },
});

window.ExecutedTasksView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = new (BeakerPageableCollection.extend({
            url: _.result(this.model, 'url') + '/executed-tasks/',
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
            {name: 'distro', label: 'Distro'},
            {name: 'osmajor', label: 'OSMajor'},
            {name: 'variant', label: 'Variant'},
            {name: 'arch', label: 'Arch'},
            {name: 'system', label: 'System'},
            {name: 'whiteboard', label: 'Recipe Whiteboard'},
            {name: 'started_at', label: 'Start Time', cell: BackgridDateTimeCell},
            {name: 'finished_at', label: 'Finish Time', cell: BackgridDateTimeCell},
            {name: 'status', label: 'Status'},
            {name: 'result', label: 'Result'},
        ];
        if (options.hide_distro_tree) {
            var hidden = ['distro_tree_id', 'distro', 'osmajor', 'variant', 'arch'];
            var is_hidden = function (column) { return _.contains(hidden, column.name); };
            options.columns = _.reject(options.columns, is_hidden);
            options.query_builder_columns = _.reject(options.query_builder_columns, is_hidden);
        }
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
