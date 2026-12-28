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
    events: {
        'click .toggle-results': 'toggle_results',
    },
    render: function () {
        var name = this.model.get('name');
        var id = this.model.get('task_id');
        this.$el.empty()
            .append('<button type="button" class="btn btn-link toggle-results" aria-label="Results" ' +
                    'aria-expanded="false"><i class="fa fa-caret-right"></i></button>')
            .append(id ? link('tasks/' + id, name) : document.createTextNode(name));
        return this;
    },
    toggle_results: function () {
        var expand = !this.result_rows;
        this.$('.toggle-results').attr('aria-expanded', String(expand))
            .find('i').toggleClass('fa-caret-right', !expand).toggleClass('fa-caret-down', expand);
        if (expand) {
            this.show_result_rows($('<tr class="task-result"/>').append(
                this.full_width_cell().html('<i class="fa fa-spinner fa-spin"></i> Loading&hellip;')));
            this.request = $.ajax({
                url: beaker_url_prefix + 'recipes/' + this.model.get('recipe_id') +
                    '/tasks/' + this.model.get('id') + '/results/',
                dataType: 'json',
                success: _.bind(this.results_loaded, this),
                error: _.bind(this.results_failed, this),
            });
        } else {
            this.request.abort();
            this.result_rows.remove();
            this.result_rows = null;
        }
    },
    show_result_rows: function (rows) {
        if (this.result_rows)
            this.result_rows.remove();
        this.result_rows = $(rows).insertAfter(this.$el.closest('tr'));
    },
    full_width_cell: function () {
        return $('<td/>').attr('colspan', this.column.collection.length);
    },
    results_loaded: function (data) {
        var columns = this.column.collection;
        this.show_result_rows(_.isEmpty(data.entries) ?
            $('<tr class="task-result"/>').append(this.full_width_cell().text('No results')) :
            _.map(data.entries, function (result) {
                return $('<tr class="task-result"/>').append(columns.map(function (column) {
                    return result_cell(column.get('name'), result);
                })).get(0);
            }));
    },
    results_failed: function (xhr) {
        if (xhr.statusText != 'abort') {
            this.show_result_rows($('<tr class="task-result"/>').append(
                this.full_width_cell().append(alert_for_xhr(xhr, 'Failed to load results'))));
        }
    },
});

var result_cell = function (column_name, result) {
    var cell = $('<td/>');
    switch (column_name) {
        case 'name':
            return cell.addClass('task-result-label').text(result.label);
        case 'started_at':
            return cell.text(BackgridDateTimeCell.prototype.formatter.fromRaw(result.started_at));
        case 'logs':
            return cell.html(JST['logs-list'](result));
        case 'result':
            return cell.html(JST['backgrid-result-cell'](result));
        case 'score':
            return cell.text(result.score === null ? '' : result.score);
        default:
            return cell;
    }
};

var DurationCell = Backgrid.Cell.extend({
    className: 'duration-cell',
    format: function (milliseconds) {
        return moment.duration(milliseconds).format(
            Math.abs(milliseconds) < 24 * 60 * 60 * 1000 ? 'h:mm:ss' : 'd [days] h:mm:ss',
            {trim: false});
    },
    render: function () {
        var started_at = this.model.get('started_at');
        var finished_at = this.model.get('finished_at');
        var kill_time = this.model.get('kill_time');
        var text = '';
        if (started_at && finished_at)
            text = this.format(moment(finished_at).diff(moment(started_at)));
        else if (started_at && kill_time)
            text = 'Time Remaining ' + this.format(moment(kill_time).diff(moment()));
        this.$el.text(text);
        return this;
    },
});

var LogsCell = Backgrid.Cell.extend({
    className: 'logs-cell',
    render: function () {
        this.$el.html(JST['logs-list']({logs: this.model.get('logs')}));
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

window.ExecutedTasks = BeakerPageableCollection.extend({
    initialize: function (models, options) {
        this.url = options.url;
    },
});

window.ExecutedTasksView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model instanceof ExecutedTasks ? this.model :
            new ExecutedTasks([], {url: _.result(this.model, 'url') + '/executed-tasks/'});
        options.name = 'executed tasks';
        options.columns = [
            {name: 't_id', label: 'Run ID', cell: BackgridRecipeTaskIdCell, editable: false},
            {name: 'name', label: 'Task', cell: ExecutedTaskCell, editable: false},
            {name: 'version', label: 'Version', cell: 'string', editable: false},
            {name: 'distro_tree_id', label: 'Distro Tree', cell: DistroTreeIdCell, editable: false, sortable: false},
            {name: 'system', label: 'System', cell: ExecutedTaskSystemCell, editable: false},
            {name: 'started_at', label: 'Start Time', cell: BackgridDateTimeCell, editable: false},
            {name: 'finished_at', label: 'Finish Time', cell: BackgridDateTimeCell, editable: false},
            {name: 'duration', label: 'Duration', cell: DurationCell, editable: false, sortable: false},
            {name: 'logs', label: 'Logs', cell: LogsCell, editable: false, sortable: false},
            {name: 'status', label: 'Status', cell: BackgridStatusCell, editable: false},
            {name: 'result', label: 'Result', cell: BackgridResultCell, editable: false},
            {name: 'score', label: 'Score', cell: 'string', editable: false, sortable: false},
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
