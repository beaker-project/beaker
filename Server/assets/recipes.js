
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

var CloneCell = Backgrid.Cell.extend({
    className: 'clone-cell',
    render: function () {
        this.$el.empty().append(
            link('jobs/clone?recipeset_id=' + this.model.get('recipeset_id'), 'Clone RecipeSet')
                .addClass('btn'));
        return this;
    },
});

window.RecipesView = StatusSearchGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'recipes';
        options.columns = [
            {name: 'id', label: 'ID', cell: RecipeIdCell, editable: false},
            {name: 'whiteboard', label: 'Whiteboard', cell: 'string', editable: false},
            {name: 'arch', label: 'Arch', cell: 'string', editable: false},
            {name: 'system', label: 'System', cell: BackgridRecipeSystemCell, editable: false},
            {name: 'distro_tree', label: 'Distro Tree', cell: DistroTreeCell, editable: false, sortable: false},
            {name: 'task_counts', label: 'Progress', cell: BackgridProgressCell, editable: false, sortable: false},
            {name: 'status', label: 'Status', cell: BackgridJobStatusCell, editable: false},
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
        StatusSearchGrid.prototype.initialize.apply(this, arguments);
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
