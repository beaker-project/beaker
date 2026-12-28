// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.
;(function () {

window.SystemLabInfo = Backbone.Model.extend({
    initialize: function (attributes, options) {
        this.system = options.system;
    },
    isNew: function () {
        return false;
    },
    url: function () {
        return _.result(this.system, 'url') + 'lab-info';
    },
});

var format_cost = function (value) {
    return value.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
};

var parse_number = function (text) {
    var number = Number(text.replace(/[$,\s]/g, ''));
    return isNaN(number) ? text : number;
};

window.SystemLabInfoView = Backbone.View.extend({
    template: JST['system-lab-info'],
    fields: [
        {name: 'orig_cost', label: 'Original Cost', format: format_cost, parse: parse_number},
        {name: 'curr_cost', label: 'Current Cost', format: format_cost, parse: parse_number},
        {name: 'dimensions', label: 'Dimensions', format: String, parse: String},
        {name: 'weight', label: 'Weight', format: String, parse: parse_number},
        {name: 'wattage', label: 'Wattage', format: String, parse: parse_number},
        {name: 'cooling', label: 'Cooling', format: String, parse: parse_number},
    ],
    events: {
        'submit form': 'save',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.render();
    },
    render: function () {
        var model = this.model;
        this.$el.html(this.template({
            can_edit: this.can_edit,
            fields: _.map(this.fields, function (field) {
                var value = model.get(field.name);
                return {name: field.name, label: field.label,
                        value: value === null ? '' : field.format(value)};
            }),
        }));
        return this;
    },
    save: function (evt) {
        evt.preventDefault();
        var $form = $(evt.currentTarget);
        $form.find('.alert').remove();
        $form.find('[type=submit]').button('loading');
        var changes = _.object(_.map(this.fields, function (field) {
            var text = $.trim($form.find('[name=' + field.name + ']').val());
            return [field.name, text ? field.parse(text) : null];
        }));
        this.model.save(changes, {patch: true, wait: true})
            .done(_.bind(function () {
                this.render();
                $.bootstrapGrowl('<h4>Saved Lab Info</h4>', {type: 'success'});
            }, this))
            .fail(function (xhr) {
                $form.find('[type=submit]').button('reset');
                $form.append(alert_for_xhr(xhr));
            });
    },
});

})();
