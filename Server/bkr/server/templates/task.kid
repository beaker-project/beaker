<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:py="http://purl.org/kid/ns#"
    py:extends="'master.kid'">

<head>
    <meta content="text/html; charset=UTF-8" http-equiv="content-type" py:replace="''"/>

    <title>Task ${task['name']}</title>
</head>

<body class="with-localised-datetimes">
    <div id="task-view"></div>
    <h2>Executed Tasks</h2>
    <div id="executed-tasks"></div>

    <script type="text/javascript">
        var task = new Task(${tg.to_json(task)}, {parse: true, url: ${tg.to_json(url)}});
        $(function() {
            new TaskView({model: task, el: $('#task-view')});
            new ExecutedTasksView({model: task, el: $('#executed-tasks')})
                .collection.fetch({reset: true});
        });
    </script>
</body>
</html>
