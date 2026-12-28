// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Devices = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var DeviceCell = Backgrid.StringCell.extend({
    className: 'device-cell',
    render: function () {
        this.$el.empty().append($('<a/>')
            .attr('href', beaker_url_prefix + '?q=devices.id:' + this.model.get('id'))
            .text(this.model.get('description') || '(no description)'));
        return this;
    },
});

window.DevicesView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'devices';
        options.columns = [
            {name: 'description', label: 'Description', cell: DeviceCell, editable: false},
            {name: 'class', label: 'Type', cell: 'string', editable: false},
            {name: 'bus', label: 'Bus', cell: 'string', editable: false},
            {name: 'driver', label: 'Driver', cell: 'string', editable: false},
            {name: 'vendor_id', label: 'Vendor ID', cell: 'string', editable: false},
            {name: 'device_id', label: 'Device ID', cell: 'string', editable: false},
            {name: 'subsys_vendor_id', label: 'Subsys Vendor ID', cell: 'string', editable: false},
            {name: 'subsys_device_id', label: 'Subsys Device ID', cell: 'string', editable: false},
            {name: 'fw_version', label: 'Firmware Version', cell: 'string', editable: false},
        ];
        options.query_builder_columns = options.columns;
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();
