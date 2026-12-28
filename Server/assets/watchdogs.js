// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Watchdogs = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var link = function (path, text) {
    return $('<a/>').attr('href', beaker_url_prefix + path).text(text);
};

var JobCell = Backgrid.Cell.extend({
    className: 'job-cell',
    render: function () {
        var id = this.model.get('job_id');
        this.$el.empty().append(link('jobs/' + id, 'J:' + id));
        return this;
    },
});

var RecipeCell = Backgrid.Cell.extend({
    className: 'recipe-cell',
    render: function () {
        var id = this.model.get('recipe_id');
        this.$el.empty().append(link('recipes/' + id, 'R:' + id));
        return this;
    },
});

var TaskCell = Backgrid.StringCell.extend({
    className: 'task-cell',
    render: function () {
        var name = this.model.get('task') || '';
        var id = this.model.get('task_id');
        this.$el.empty().append(id ? link('tasks/' + id, name) : document.createTextNode(name));
        return this;
    },
});

window.WatchdogsView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'watchdogs';
        options.columns = [
            {name: 'job_id', label: 'Job ID', cell: JobCell, editable: false},
            {name: 'recipe_id', label: 'Recipe ID', cell: RecipeCell, editable: false},
            {name: 'system', label: 'System', cell: BackgridRecipeSystemCell, editable: false},
            {name: 'lab_controller', label: 'Lab Controller', cell: 'string', editable: false},
            {name: 'task', label: 'Task Name', cell: TaskCell, editable: false},
            {name: 'kill_time', label: 'Kill Time', cell: BackgridDateTimeCell, editable: false},
        ];
        options.query_builder_columns = options.columns;
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
