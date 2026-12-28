// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Distros = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var DistroCell = Backgrid.StringCell.extend({
    className: 'distro-cell',
    render: function () {
        this.$el.empty().append($('<a/>')
            .attr('href', beaker_url_prefix + 'distros/view?id=' + this.model.get('id'))
            .text(this.model.get(this.column.get('name'))));
        return this;
    },
});

window.DistrosView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'distros';
        options.columns = [
            {name: 'id', label: 'ID', cell: DistroCell, editable: false},
            {name: 'name', label: 'Name', cell: DistroCell, editable: false},
            {name: 'osmajor', label: 'OS Major Version', cell: 'string', editable: false},
            {name: 'osminor', label: 'OS Minor Version', cell: 'string', editable: false},
            {name: 'created_at', label: 'Date Created', cell: BackgridDateTimeCell, editable: false},
        ];
        options.query_builder_columns = options.columns.concat([
            {name: 'tags', label: 'Tag', cell: 'string'},
        ]);
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
