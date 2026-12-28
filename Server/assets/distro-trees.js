// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.DistroTrees = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var IdCell = Backgrid.Cell.extend({
    className: 'distro-tree-id-cell',
    render: function () {
        var id = this.model.get('id');
        this.$el.empty().append($('<a/>')
            .attr('href', beaker_url_prefix + 'distrotrees/' + id)
            .text(id));
        return this;
    },
});

var DistroCell = Backgrid.StringCell.extend({
    className: 'distro-cell',
    render: function () {
        var distro = new Distro({id: this.model.get('distro_id'), name: this.model.get('distro')});
        this.$el.html(distro.toHTML());
        return this;
    },
});

var ProvisionCell = Backgrid.Cell.extend({
    className: 'provision-cell',
    render: function () {
        this.$el.empty().append($('<a class="btn">Provision</a>')
            .attr('href', beaker_url_prefix + 'reserveworkflow/?distro_tree_id=' + this.model.get('id')));
        return this;
    },
});

window.DistroTreesView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'distro trees';
        var columns = [
            {name: 'id', label: 'ID', cell: IdCell, editable: false},
            {name: 'distro', label: 'Distro', cell: DistroCell, editable: false},
            {name: 'variant', label: 'Variant', cell: 'string', editable: false},
            {name: 'arch', label: 'Arch', cell: 'string', editable: false},
            {name: 'osmajor', label: 'OS Major Version', cell: 'string', editable: false},
            {name: 'osminor', label: 'OS Minor Version', cell: 'string', editable: false},
            {name: 'created_at', label: 'Date Created', cell: BackgridDateTimeCell, editable: false},
        ];
        options.columns = columns.concat([
            {name: 'provision', label: 'Provision', cell: ProvisionCell, editable: false, sortable: false},
        ]);
        options.query_builder_columns = columns.concat([
            {name: 'tags', label: 'Tag', cell: 'string'},
        ]);
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
