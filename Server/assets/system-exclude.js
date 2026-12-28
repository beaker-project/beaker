// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.SystemExcludedFamilies = Backbone.Model.extend({
    initialize: function (attributes, options) {
        this.system = options.system;
    },
    isNew: function () {
        return false;
    },
    url: function () {
        return _.result(this.system, 'url') + 'excluded-families';
    },
});

var CATEGORIES = [
    {name: 'RHEL', prefix: 'RedHatEnterprise'},
    {name: 'Fedora', prefix: 'Fedora'},
    {name: 'Other', prefix: ''},
];

var group_by_category = function (families) {
    var groups = _.groupBy(_.sortBy(families, 'osmajor'), function (family) {
        return _.find(CATEGORIES, function (category) {
            return family.osmajor.startsWith(category.prefix);
        }).name;
    });
    return _.map(CATEGORIES, function (category) {
        return {name: category.name, families: groups[category.name] || []};
    });
};

window.SystemExcludedFamiliesView = Backbone.View.extend({
    template: JST['system-excluded-families'],
    events: {
        'click .toggle-all': 'toggle_all',
        'click .toggle-arch': 'toggle_arch',
        'click .toggle-category': 'toggle_category',
        'click .toggle-versions': 'toggle_versions',
        'change .majorCheckbox': 'major_changed',
        'change .os-version-list input': 'version_changed',
        'input .filter input': 'filter_changed',
        'click .save': 'save',
        'click .back-to-top button': 'back_to_top',
    },
    initialize: function (options) {
        this.can_edit = options.can_edit;
        this.arches = options.arches;
        this.families = options.families;
        this.render();
        $(window).on('scroll', _.bind(this.scrolled, this));
    },
    render: function () {
        var excluded = _.groupBy(this.model.get('entries'), function (entry) {
            return JSON.stringify([entry.arch, entry.osmajor, entry.osminor]);
        });
        this.$el.html(this.template({
            can_edit: this.can_edit,
            arches: this.arches,
            categories: group_by_category(this.families),
            is_excluded: function (arch, osmajor, osminor) {
                return _.has(excluded, JSON.stringify([arch, osmajor, osminor]));
            },
        }));
        this.update_majors(this.$('.majorCheckbox'));
        this.$('.available-archs a:first').tab('show');
        return this;
    },
    versions_of: function (major) {
        return $(major).closest('.os-family').find('.os-version-list input');
    },
    update_majors: function (majors) {
        var view = this;
        _.each(majors, function (major) {
            var versions = view.versions_of(major);
            if (major.checked)
                versions.prop('checked', false);
            major.indeterminate = versions.is(':checked');
        });
    },
    toggle: function (majors) {
        majors.prop('checked', !majors.prop('checked'));
        this.update_majors(majors);
    },
    toggle_all: function () {
        this.toggle(this.$('.majorCheckbox'));
    },
    toggle_arch: function (evt) {
        this.toggle($(evt.currentTarget).closest('.tab-pane')
            .find('.majorCheckbox:not(.filtered-out)'));
    },
    toggle_category: function (evt) {
        this.toggle($(evt.currentTarget).closest('.category-list')
            .find('.majorCheckbox:not(.filtered-out)'));
    },
    toggle_versions: function (evt) {
        $(evt.currentTarget).siblings('.os-version-list').collapse('toggle');
    },
    major_changed: function (evt) {
        this.update_majors([evt.currentTarget]);
    },
    version_changed: function (evt) {
        var major = $(evt.currentTarget).closest('.os-family').find('.majorCheckbox');
        if (evt.currentTarget.checked)
            major.prop('checked', false);
        this.update_majors(major);
    },
    filter_changed: function (evt) {
        var text = $(evt.currentTarget).val().toLowerCase();
        this.$('.archs-list label').each(function () {
            var matches = $(this).find('span').text().toLowerCase().indexOf(text) != -1;
            $(this).parent().toggle(matches);
            $(this).find('input').toggleClass('filtered-out', !matches);
        });
    },
    save: function (evt) {
        var $button = $(evt.currentTarget);
        this.$('.alert').remove();
        $button.button('loading');
        var entries = _.map(this.$('.archs-list input:checked').get(), function (input) {
            var major = $(input).hasClass('majorCheckbox');
            return {
                arch: $(input).closest('.tab-pane').attr('data-arch'),
                osmajor: $(input).closest('.os-family').attr('data-osmajor'),
                osminor: major ? null : $(input).attr('data-osminor'),
            };
        });
        this.model.save({entries: entries}, {wait: true})
            .always(function () { $button.button('reset'); })
            .done(function () {
                $.bootstrapGrowl('<h4>Saved Excluded Families</h4>', {type: 'success'});
            })
            .fail(function (xhr) { $button.after(alert_for_xhr(xhr)); });
    },
    back_to_top: function () {
        $(window).scrollTop(0);
    },
    scrolled: function () {
        this.$('.back-to-top').toggle(this.$el.is(':visible') && $(window).scrollTop() > 350);
    },
});

})();
