// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Systems = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
    parseRecords: function (response) {
        return _.map(response.entries, function (entry) {
            var record = _.omit(entry, 'cpu');
            _.each(entry.cpu, function (value, name) {
                record['cpu.' + name] = value;
            });
            return record;
        });
    },
});

var SystemNameCell = Backgrid.StringCell.extend({
    render: function () {
        var fqdn = this.model.get('fqdn');
        this.$el.empty().append($('<a/>')
            .attr('href', beaker_url_prefix + 'view/' + encodeURIComponent(fqdn))
            .text(fqdn));
        return this;
    },
});

var list_cell = function (separator) {
    return Backgrid.Cell.extend({
        className: 'list-cell',
        render: function () {
            var values = this.model.get(this.column.get('name'));
            this.$el.text(values.join(separator));
            return this;
        },
    });
};

var LoanCommentCell = Backgrid.StringCell.extend({
    render: function () {
        this.$el.text((this.model.get('loan_comment') || '').slice(0, 70));
        return this;
    },
});

var COLUMNS = [
    {name: 'fqdn', label: 'Name', cell: SystemNameCell},
    {name: 'arches', label: 'Arch', cell: list_cell(', '), sortable: false},
    {name: 'vendor', label: 'Vendor'},
    {name: 'model', label: 'Model'},
    {name: 'added_at', label: 'Added', cell: BackgridDateTimeCell},
    {name: 'cpu.cores', label: 'CPU Cores', numeric: true},
    {name: 'cpu.family', label: 'CPU Family', numeric: true},
    {name: 'cpu.hyper', label: 'CPU Hyper', cell: BackgridBooleanYesCell},
    {name: 'cpu.model', label: 'CPU Model', numeric: true},
    {name: 'cpu.model_name', label: 'CPU Model Name'},
    {name: 'cpu.processors', label: 'CPU Processors', numeric: true},
    {name: 'cpu.sockets', label: 'CPU Sockets', numeric: true},
    {name: 'cpu.speed', label: 'CPU Speed', numeric: true},
    {name: 'cpu.stepping', label: 'CPU Stepping', numeric: true},
    {name: 'cpu.vendor', label: 'CPU Vendor'},
    {name: 'hypervisor', label: 'Hypervisor'},
    {name: 'lab_controller', label: 'Lab Controller'},
    {name: 'inventoried_at', label: 'Last Inventoried', cell: BackgridDateTimeCell},
    {name: 'lender', label: 'Lender'},
    {name: 'loan_comment', label: 'Loan Comment', cell: LoanCommentCell},
    {name: 'loaned_to', label: 'Loaned To'},
    {name: 'location', label: 'Location'},
    {name: 'memory', label: 'Memory', numeric: true},
    {name: 'notes', label: 'Notes', cell: list_cell(' ---- '), sortable: false},
    {name: 'numa_nodes', label: 'NUMA Nodes', numeric: true},
    {name: 'owner', label: 'Owner'},
    {name: 'pools', label: 'Pools', cell: list_cell(' '), sortable: false},
    {name: 'power_type', label: 'Power Type'},
    {name: 'reserved_at', label: 'Reserved', cell: BackgridDateTimeCell},
    {name: 'serial', label: 'Serial Number'},
    {name: 'status', label: 'Status'},
    {name: 'type', label: 'Type'},
    {name: 'user', label: 'User'},
];

var SEARCH_ONLY_COLUMNS = [
    {name: 'cpu.flags', label: 'CPU Flags'},
    {name: 'devices.class', label: 'Device Class'},
    {name: 'devices.description', label: 'Device Description'},
    {name: 'devices.device_id', label: 'Device ID'},
    {name: 'devices.driver', label: 'Device Driver'},
    {name: 'devices.subsys_device_id', label: 'Device Subsystem ID'},
    {name: 'devices.subsys_vendor_id', label: 'Device Subsystem Vendor ID'},
    {name: 'devices.vendor_id', label: 'Device Vendor ID'},
    {name: 'disks.model', label: 'Disk Model'},
    {name: 'disks.phys_sector_size', label: 'Disk Physical Sector Size', numeric: true},
    {name: 'disks.sector_size', label: 'Disk Sector Size', numeric: true},
    {name: 'disks.size', label: 'Disk Size', numeric: true},
];

var DEFAULT_COLUMNS = ['fqdn', 'arches', 'vendor', 'model', 'loaned_to', 'status', 'type', 'user'];

var STORAGE_KEY = 'beaker_system_columns';

var load_columns = function () {
    var names;
    try {
        names = JSON.parse(localStorage.getItem(STORAGE_KEY));
    } catch (e) {
        names = null;
    }
    names = _.intersection(_.pluck(COLUMNS, 'name'), _.isArray(names) ? names : []);
    return _.isEmpty(names) ? DEFAULT_COLUMNS : names;
};

var SystemColumnsView = Backbone.View.extend({
    tagName: 'div',
    className: 'system-columns well well-small',
    template: JST['system-columns'],
    events: {
        'change input': 'changed',
        'click .select-none': 'select_none',
        'click .select-all': 'select_all',
        'click .select-default': 'select_default',
    },
    selectable_columns: function () {
        return this.collection.filter(function (column) {
            return _.findWhere(COLUMNS, {name: column.get('name')});
        });
    },
    render: function () {
        this.$el.html(this.template({
            columns: _.map(this.selectable_columns(), function (column) {
                return {name: column.get('name'), label: column.get('label'),
                        shown: column.get('renderable')};
            }),
        }));
        return this;
    },
    changed: function () {
        this.show(_.pluck(this.$('input:checked').get(), 'value'));
    },
    show: function (names) {
        _.each(this.selectable_columns(), function (column) {
            column.set('renderable', _.contains(names, column.get('name')));
        });
        localStorage.setItem(STORAGE_KEY, JSON.stringify(names));
        this.render();
    },
    select_none: function (evt) {
        evt.preventDefault();
        this.show([]);
    },
    select_all: function (evt) {
        evt.preventDefault();
        this.show(_.pluck(COLUMNS, 'name'));
    },
    select_default: function (evt) {
        evt.preventDefault();
        this.show(DEFAULT_COLUMNS);
    },
});

window.SystemsView = BeakerGrid.extend({
    events: {
        'click .toggle-columns': 'toggle_columns',
    },
    initialize: function (options) {
        var shown = load_columns();
        options.collection = this.model;
        options.name = 'systems';
        options.columns = _.map(COLUMNS, function (column) {
            return _.extend({cell: 'string', editable: false,
                             renderable: _.contains(shown, column.name)},
                            _.omit(column, 'numeric'));
        }).concat(options.extra_columns || []);
        var key_columns = _.map(options.keys, function (key) {
            return {name: 'key.' + key.name, label: 'Key ' + key.name, numeric: key.numeric};
        });
        options.query_builder_columns = _.chain(COLUMNS)
            .union(SEARCH_ONLY_COLUMNS, key_columns)
            .map(function (column) {
                return {name: column.name, label: column.label,
                        cell: column.numeric ? Backgrid.NumberCell : column.cell};
            })
            .sortBy(function (column) {
                return column.name == 'fqdn' ? '' : column.label.toLowerCase();
            })
            .value();
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
    render: function () {
        BeakerGrid.prototype.render.apply(this, arguments);
        this.$el.addClass('systems-grid');
        this.columns_view = new SystemColumnsView({collection: this.grid.columns});
        this.columns_view.render().$el.hide().insertBefore(this.grid.el);
        $('<button type="button" class="btn toggle-columns">Columns</button>')
            .insertAfter(this.filter_control.el);
    },
    toggle_columns: function () {
        this.columns_view.$el.toggle();
    },
});

var reserve_cell = function (params) {
    return Backgrid.Cell.extend({
        className: 'reserve-cell',
        render: function () {
            var query = $.param(_.extend({system: this.model.get('fqdn')}, params));
            this.$el.empty().append($('<a class="btn"/>')
                .attr('href', beaker_url_prefix + 'reserveworkflow/?' + query)
                .text(this.model.get('is_free') ? 'Reserve Now' : 'Queue Reservation'));
            return this;
        },
    });
};

window.ReserveSystemsView = SystemsView.extend({
    initialize: function (options) {
        options.extra_columns = [{name: 'is_free', label: 'Action', editable: false,
                                  sortable: false, cell: reserve_cell(options.reserve_params)}];
        SystemsView.prototype.initialize.apply(this, arguments);
    },
});

})();
