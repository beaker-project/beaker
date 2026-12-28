<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:py="http://purl.org/kid/ns#"
    py:extends="'master.kid'">
<head>
<meta content="text/html; charset=utf-8" http-equiv="Content-Type" py:replace="''"/>
<title>$title</title>
</head>
<body>
<div class="page-header">
  <h1>$title</h1>
</div>
<script type="text/javascript">
$(function () {
    new CSVExportView({
        el: $('#csv-export'),
        csv_type: ${tg.to_json(csv_type)},
    });
});
</script>
<div id="csv-export"></div>
</body>
</html>
