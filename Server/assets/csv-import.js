// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.CSVImportView = Backbone.View.extend({
    template: JST['csv-import'],
    log_template: JST['csv-import-log'],
    events: {
        'submit form': 'submit',
    },
    initialize: function () {
        this.$el.html(this.template());
    },
    submit: function (evt) {
        evt.preventDefault();
        var file = this.$('[name=csv_file]')[0].files[0];
        if (!file)
            return;
        var $button = this.$('button'), $result = this.$('.import-result').empty();
        $button.button('loading');
        $.ajax({
            url: beaker_url_prefix + 'csv-imports',
            type: 'POST',
            contentType: 'text/csv',
            data: file,
            processData: false,
            dataType: 'json',
        })
            .always(function () { $button.button('reset'); })
            .done(_.bind(function (data) { $result.html(this.log_template(data)); }, this))
            .fail(function (xhr) { $result.append(alert_for_xhr(xhr)); });
    },
});

})();
