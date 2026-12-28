// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Reservations = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var SystemCell = Backgrid.StringCell.extend({
    render: function () {
        var fqdn = this.model.get('fqdn');
        this.$el.empty().append($('<a/>')
            .attr('href', beaker_url_prefix + 'view/' + encodeURIComponent(fqdn))
            .text(fqdn));
        return this;
    },
});

var PoolsCell = Backgrid.Cell.extend({
    className: 'pools-cell',
    render: function () {
        this.$el.text(this.model.get('pools').join(' '));
        return this;
    },
});

window.ReservationsView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'reservations';
        options.columns = [
            {name: 'fqdn', label: 'Name', cell: SystemCell, editable: false},
            {name: 'loaned_to', label: 'Loaned To', cell: 'string', editable: false},
            {name: 'pools', label: 'Pools', cell: PoolsCell, editable: false, sortable: false},
            {name: 'started_at', label: 'Reserved', cell: BackgridDateTimeCell, editable: false},
            {name: 'user', label: 'User', cell: 'string', editable: false},
        ];
        options.query_builder_columns = options.columns;
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
