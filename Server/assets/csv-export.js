// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var CSV_TYPES = [
    ['system', 'Systems'],
    ['system_id', 'Systems (for modification)'],
    ['labinfo', 'System LabInfo'],
    ['power', 'System Power'],
    ['exclude', 'System Excluded Families'],
    ['install', 'System Install Options'],
    ['keyvalue', 'System Key/Values'],
    ['system_pool', 'System Pools'],
    ['user_group', 'User Groups'],
];

window.CSVExportView = Backbone.View.extend({
    template: JST['csv-export'],
    events: {
        'submit form': 'submit',
    },
    initialize: function (options) {
        this.$el.html(this.template({types: CSV_TYPES, csv_type: options.csv_type}));
    },
    submit: function (evt) {
        evt.preventDefault();
        window.location = beaker_url_prefix + 'csv-exports/'
                + this.$('[name=csv_type]:checked').val();
    },
});

})();
