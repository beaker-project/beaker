<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:py="http://purl.org/kid/ns#"
    py:extends="'master.kid'">
<head>
    <meta content="text/html; charset=UTF-8" http-equiv="content-type" py:replace="''"/>
    <title>${value}</title>
    <script type="text/javascript">
    var distro_tree = new Backbone.Model(${tg.to_json(distro_tree)});
    distro_tree.url = ${tg.to_json(url)};
    $(function () {
        new DistroTreeLabControllers({
            model: distro_tree,
            el: $('#lab-controllers'),
            can_edit: ${tg.to_json(can_edit)},
            lab_controllers: ${tg.to_json(lab_controllers)},
        });
        new DistroTreeInstallOptions({
            model: distro_tree,
            el: $('#install-options'),
            can_edit: ${tg.to_json(can_edit)},
        });
        new DistroTreeYumConfigs({
            model: distro_tree,
            el: $('#yum-configs'),
            filename: ${tg.to_json('%s.repo' % unicode(value).replace(' ', '-'))},
        });
        var executed_tasks = new ExecutedTasksView({
            model: distro_tree,
            el: $('#executed-tasks'),
            hide_distro_tree: true,
        });
        $('.nav-tabs a[href="#executed-tasks"]').one('show', function () {
            executed_tasks.collection.fetch({reset: true});
        });
        link_tabs_to_anchor('beaker_distrotree_tabs', '.nav-tabs');
    });
    </script>
</head>
<body class="with-localised-datetimes">
<div class="page-header">
  <h1>${value}</h1>
</div>

<table class="table table-bordered" style="max-width: 30em;">
    <tbody>
        <tr>
            <th>ID</th>
            <td>${value.id}</td>
        </tr>
        <tr>
            <th>Distro</th>
            <td>${value.distro.link}</td>
        </tr>
        <tr>
            <th>Variant</th>
            <td>${value.variant}</td>
        </tr>
        <tr>
            <th>Arch</th>
            <td>${value.arch}</td>
        </tr>
        <tr>
            <th>Date Created</th>
            <td class="datetime">${value.date_created}</td>
        </tr>
    </tbody>
</table>

<ul class="nav nav-tabs">
  <li><a data-toggle="tab" href="#lab-controllers">Lab Controllers</a></li>
  <li><a data-toggle="tab" href="#install-options">Install Options</a></li>
  <li><a data-toggle="tab" href="#repos">Repos</a></li>
  <li><a data-toggle="tab" href="#images">Images</a></li>
  <li><a data-toggle="tab" href="#executed-tasks">Executed Tasks</a></li>
</ul>

<div class="tab-content">

<div class="tab-pane" id="lab-controllers"></div>

<div class="tab-pane" id="install-options"></div>

<div class="tab-pane" id="repos">
<table class="table table-one-line-per-row table-striped">
    <thead>
        <tr>
            <th>Repo ID</th>
            <th>Type</th>
            <th style="width: 70%;">Path</th>
        </tr>
    </thead>
    <tbody>
        <tr py:for="repo in value.repos">
            <td>${repo.repo_id}</td>
            <td>${repo.repo_type}</td>
            <td>${repo.path}</td>
        </tr>
    </tbody>
</table>

<h3>Download Yum Config</h3>
<div id="yum-configs"></div>
</div>

<div class="tab-pane" id="images">
<table class="table table-one-line-per-row table-striped">
    <thead>
        <tr>
            <th>Image Type</th>
            <th>Kernel Type</th>
            <th style="width: 70%;">Path</th>
        </tr>
    </thead>
    <tbody>
        <tr py:for="image in value.images">
            <td>${image.image_type}</td>
            <td>${image.kernel_type}</td>
            <td>${image.path}</td>
        </tr>
    </tbody>
</table>
</div>

<div class="tab-pane" id="executed-tasks"></div>

</div>
</body>
</html>
