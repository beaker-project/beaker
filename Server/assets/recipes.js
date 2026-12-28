
// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Recipes = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

window.PossibleSystems = Recipes.extend({});

var link = function (path, text) {
    return $('<a/>').attr('href', beaker_url_prefix + path).text(text);
};

var RecipeIdCell = Backgrid.Cell.extend({
    className: 'recipe-id-cell',
    render: function () {
        this.$el.empty().append(link('recipes/' + this.model.get('id'), this.model.get('t_id')));
        return this;
    },
});

var DistroTreeCell = Backgrid.StringCell.extend({
    className: 'distro-tree-cell',
    render: function () {
        var id = this.model.get('distro_tree_id');
        this.$el.empty().append(id && link('distrotrees/' + id, this.model.get('distro_tree')));
        return this;
    },
});

var ProgressCell = Backgrid.Cell.extend({
    className: 'progress-cell',
    bars: {none: 'default', pass: 'success', warn: 'warning', fail: 'danger', panic: 'info'},
    render: function () {
        var counts = this.model.get('task_counts');
        this.$el.empty();
        if (!counts.total)
            return this;
        var completed = 0;
        var progress = $('<div class="progress"/>');
        _.each(this.bars, function (bar, result) {
            completed += counts[result];
            $('<div/>').addClass('bar bar-' + bar)
                .css('width', (100.0 * counts[result] / counts.total).toFixed(3) + '%')
                .appendTo(progress);
        });
        this.$el.text(Math.floor(100.0 * completed / counts.total) + '%').append(progress);
        return this;
    },
});

var StatusCell = BackgridStatusCell.extend({
    render: function () {
        if (!this.model.get('is_dirty'))
            return BackgridStatusCell.prototype.render.apply(this, arguments);
        this.$el.html('<span class="statusDirty">Updating&hellip;</span>');
        return this;
    },
});

var CloneCell = Backgrid.Cell.extend({
    className: 'clone-cell',
    render: function () {
        this.$el.empty().append(
            link('jobs/clone?recipeset_id=' + this.model.get('recipeset_id'), 'Clone RecipeSet')
                .addClass('btn'));
        return this;
    },
});

window.RecipesView = BeakerGrid.extend({
    events: {
        'click .quick-search button': 'quick_search',
    },
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'recipes';
        options.columns = [
            {name: 'id', label: 'ID', cell: RecipeIdCell, editable: false},
            {name: 'whiteboard', label: 'Whiteboard', cell: 'string', editable: false},
            {name: 'arch', label: 'Arch', cell: 'string', editable: false},
            {name: 'system', label: 'System', cell: BackgridRecipeSystemCell, editable: false},
            {name: 'distro_tree', label: 'Distro Tree', cell: DistroTreeCell, editable: false, sortable: false},
            {name: 'progress', label: 'Progress', cell: ProgressCell, editable: false, sortable: false},
            {name: 'status', label: 'Status', cell: StatusCell, editable: false},
            {name: 'result', label: 'Result', cell: BackgridResultCell, editable: false},
            {name: 'action', label: 'Action', cell: CloneCell, editable: false, sortable: false},
        ];
        options.query_builder_columns = [
            {name: 'id', label: 'ID', cell: Backgrid.NumberCell},
            {name: 'whiteboard', label: 'Whiteboard'},
            {name: 'arch', label: 'Arch'},
            {name: 'system', label: 'System'},
            {name: 'distro', label: 'Distro'},
            {name: 'status', label: 'Status'},
            {name: 'result', label: 'Result'},
        ];
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
    render: function () {
        BeakerGrid.prototype.render.apply(this, arguments);
        var buttons = $('<div class="btn-group quick-search"/>');
        _.each(['Queued', 'Running', 'Completed'], function (status) {
            $('<button type="button" class="btn"/>').val(status).text(status).appendTo(buttons);
        });
        this.filter_control.$el.append(' ', buttons);
    },
    quick_search: function (evt) {
        this.filter_control.val('status:' + evt.currentTarget.value);
        this.filter_control.submit();
    },
});

var SystemLinkCell = Backgrid.StringCell.extend({
    className: 'system-cell',
    render: function () {
        var fqdn = this.model.get('fqdn');
        this.$el.empty().append(link('view/' + encodeURIComponent(fqdn), fqdn));
        return this;
    },
});

var UserEmailCell = Backgrid.StringCell.extend({
    className: 'user-cell',
    render: function () {
        var user = this.model.get('user');
        this.$el.empty().append(user && $('<a/>')
            .attr('href', 'mailto:' + this.model.get('user_email')).text(user));
        return this;
    },
});

window.PossibleSystemsView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.filterable = false;
        options.columns = [
            {name: 'fqdn', label: 'Name', cell: SystemLinkCell, editable: false, sortable: false},
            {name: 'loaned_to', label: 'Loaned', cell: 'string', editable: false, sortable: false},
            {name: 'user', label: 'User', cell: UserEmailCell, editable: false, sortable: false},
        ];
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
