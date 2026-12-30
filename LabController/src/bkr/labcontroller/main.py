# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import signal
import sys
from datetime import datetime, timezone
from optparse import OptionParser
from xmlrpc.server import SimpleXMLRPCDispatcher, XMLRPCDocGenerator

import daemon
import gevent
import gevent.event
import gevent.monkey
import gevent.pool
import gevent.pywsgi
from daemon import pidfile
from flask.wrappers import Request, Response
from werkzeug.exceptions import (
    BadRequest,
    HTTPException,
    MethodNotAllowed,
    RequestEntityTooLarge,
)
from werkzeug.routing import Map as RoutingMap
from werkzeug.routing import Rule

from bkr.common.helpers import RepeatTimer
from bkr.labcontroller.config import get_conf, load_conf
from bkr.labcontroller.proxy import Proxy, ProxyHTTP
from bkr.log import log_to_stream, log_to_syslog

logger = logging.getLogger(__name__)

shutting_down: gevent.event.Event


class XMLRPCDispatcher(SimpleXMLRPCDispatcher, XMLRPCDocGenerator):
    def __init__(self):
        SimpleXMLRPCDispatcher.__init__(self, allow_none=True)
        XMLRPCDocGenerator.__init__(self)

    def _dispatch(self, method, params):
        """
        Custom _dispatch so we can log exceptions and the time taken to
        execute each method.
        """
        start = datetime.now(timezone.utc)
        try:
            result = SimpleXMLRPCDispatcher._dispatch(self, method, params)
        except:
            logger.exception("Error handling XML-RPC call %s", str(method))
            logger.debug(
                "Time: %s %s %s", datetime.now(timezone.utc) - start, str(method), str(params)[0:50]
            )
            raise
        logger.debug(
            "Time: %s %s %s", datetime.now(timezone.utc) - start, str(method), str(params)[0:50]
        )
        return result


class LimitedRequest(Request):
    max_content_length = 10 * 1024 * 1024  # 10MB

    def on_json_loading_failed(self, e):
        if e is None:
            return None
        return super().on_json_loading_failed(e)


class WSGIApplication:
    def __init__(self, proxy):
        self.proxy = proxy
        self.proxy_http = ProxyHTTP(proxy)
        self.xmlrpc_dispatcher = XMLRPCDispatcher()
        self.xmlrpc_dispatcher.register_instance(proxy)
        self.url_map = RoutingMap(
            [
                # pseudo-XML-RPC calls used in kickstarts:
                # (these permit GET to make it more convenient to trigger them using curl)
                Rule("/nopxe/<fqdn>", endpoint="proxy.clear_netboot"),
                Rule("/install_start/<recipe_id>", endpoint="proxy.install_start"),
                Rule("/install_done/<recipe_id>/", endpoint="proxy.install_done"),
                Rule("/install_done/<recipe_id>/<fqdn>", endpoint="proxy.install_done"),
                Rule("/postinstall_done/<recipe_id>", endpoint="proxy.postinstall_done"),
                Rule("/postreboot/<recipe_id>", endpoint="proxy.postreboot"),
                Rule("/install_fail/<recipe_id>/", endpoint="proxy.install_fail"),
                # Harness API:
                Rule(
                    "/recipes/<recipe_id>/",
                    methods=["GET"],
                    endpoint="proxy_http.get_recipe",
                ),
                Rule(
                    "/recipes/<recipe_id>/watchdog",
                    methods=["GET"],
                    endpoint="proxy_http.get_watchdog",
                ),
                Rule(
                    "/recipes/<recipe_id>/watchdog",
                    methods=["POST"],
                    endpoint="proxy_http.post_watchdog",
                ),
                Rule(
                    "/recipes/<recipe_id>/status",
                    methods=["POST"],
                    endpoint="proxy_http.post_recipe_status",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/",
                    methods=["PATCH"],
                    endpoint="proxy_http.patch_task",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/status",
                    methods=["POST"],
                    endpoint="proxy_http.post_task_status",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/results/",
                    methods=["POST"],
                    endpoint="proxy_http.post_result",
                ),
                Rule(
                    "/recipes/<recipe_id>/logs/",
                    methods=["GET"],
                    endpoint="proxy_http.list_recipe_logs",
                ),
                Rule(
                    "/recipes/<recipe_id>/logs/<path:path>",
                    methods=["GET", "PUT"],
                    endpoint="proxy_http.do_recipe_log",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/logs/",
                    methods=["GET"],
                    endpoint="proxy_http.list_task_logs",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/logs/<path:path>",
                    methods=["GET", "PUT"],
                    endpoint="proxy_http.do_task_log",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/results/<result_id>/logs/",
                    methods=["GET"],
                    endpoint="proxy_http.list_result_logs",
                ),
                Rule(
                    "/recipes/<recipe_id>/tasks/<task_id>/results/<result_id>/logs/<path:path>",
                    methods=["GET", "PUT"],
                    endpoint="proxy_http.do_result_log",
                ),
                Rule("/power/<fqdn>/", methods=["PUT"], endpoint="proxy_http.put_power"),
                Rule("/healthz/", methods=["HEAD", "GET"], endpoint="proxy_http.healthz"),
            ]
        )

    def __call__(self, environ, start_response):
        with LimitedRequest(environ) as req:
            response = self.handle_request(req)
            return response(environ, start_response)

    def handle_request(self, req):
        try:
            # Limit request data in all cases.
            if (
                req.max_content_length is not None
                and req.content_length is not None
                and req.content_length > req.max_content_length
            ):
                raise RequestEntityTooLarge()
            if req.path in ("/", "/RPC2", "/server"):
                if req.method == "POST":
                    # XML-RPC
                    if req.mimetype != "text/xml":
                        return BadRequest("XML-RPC requests must be text/xml")
                    result = self.xmlrpc_dispatcher._marshaled_dispatch(req.data)
                    return Response(response=result, content_type="text/xml")
                if req.method in ("GET", "HEAD"):
                    # XML-RPC docs
                    return Response(
                        response=self.xmlrpc_dispatcher.generate_html_documentation(),
                        content_type="text/html",
                    )
                return MethodNotAllowed()
            endpoint, args = self.url_map.bind_to_environ(req.environ).match()
            target, method = endpoint.split(".")
            if target == "proxy":
                # pseudo-XML-RPC
                result = getattr(self.proxy, method)(**args)
                return Response(response=repr(result), content_type="text/plain")
            return getattr(self.proxy_http, method)(req, **args)
        except HTTPException as e:
            return e


# Temporary hack to disable keepalive in gevent.wsgi.WSGIServer. This should be easier.
class WSGIHandler(gevent.pywsgi.WSGIHandler):
    def read_request(self, raw_requestline):
        result = super().read_request(raw_requestline)
        self.close_connection = True
        return result


# decorator to log uncaught exceptions in the WSGI application
def log_failed_requests(func):
    def _log_failed_requests(environ, start_response):
        try:
            return func(environ, start_response)
        except Exception as e:
            logger.exception(
                "Error handling request %s %s",
                environ.get("REQUEST_METHOD"),
                environ.get("PATH_INFO"),
            )
            raise

    return _log_failed_requests


def daemon_shutdown(signum, frame):
    logger.info("Received signal %s, shutting down", signum)
    shutting_down.set()


def main_loop(proxy, conf):
    """infinite daemon loop"""
    global shutting_down
    shutting_down = gevent.event.Event()
    gevent.monkey.patch_all()
    proxy.hub.renew_ssl_context()

    # define custom signal handlers
    signal.signal(signal.SIGINT, daemon_shutdown)
    signal.signal(signal.SIGTERM, daemon_shutdown)

    login = RepeatTimer(conf["RENEW_SESSION_INTERVAL"], proxy.hub._login, stop_on_exception=False)
    login.daemon = True
    login.start()

    pool = gevent.pool.Pool()
    server = gevent.pywsgi.WSGIServer(
        ("::", 8000),
        log_failed_requests(WSGIApplication(proxy)),
        handler_class=WSGIHandler,
        spawn=pool,
    )
    server.start()

    try:
        shutting_down.wait()
    finally:
        server.close()
        pool.join()
        server.stop()
        login.stop()


def main():
    parser = OptionParser()
    parser.add_option("-c", "--config", help="Full path to config file to use")
    parser.add_option(
        "-f",
        "--foreground",
        default=False,
        action="store_true",
        help="run in foreground (do not spawn a daemon)",
    )
    parser.add_option("-p", "--pid-file", help="specify a pid file")
    (opts, args) = parser.parse_args()

    if opts.config:
        load_conf(opts.config)
    conf = get_conf()
    logging.getLogger().setLevel(logging.DEBUG)

    pid_file = opts.pid_file
    if pid_file is None:
        pid_file = conf.get("PROXY_PID_FILE", "/var/run/beaker-lab-controller/beaker-proxy.pid")

    # HubProxy will try to log some stuff, even though we
    # haven't configured our logging handlers yet. So we send logs to stderr
    # temporarily here, and configure it again below.
    log_to_stream(sys.stderr, level=logging.WARNING)
    try:
        proxy = Proxy(conf=conf)
    except Exception as ex:
        sys.stderr.write("Error starting beaker-proxy: %s\n" % ex)
        sys.exit(1)

    if opts.foreground:
        log_to_stream(sys.stderr, level=logging.DEBUG)
        main_loop(proxy=proxy, conf=conf)
    else:
        # See BZ#977269
        proxy.close()
        with daemon.DaemonContext(
            pidfile=pidfile.TimeoutPIDLockFile(pid_file, acquire_timeout=0),
            detach_process=True,
            stderr=sys.stderr,
        ):
            log_to_syslog("beaker-proxy")
            main_loop(proxy=proxy, conf=conf)


if __name__ == "__main__":
    main()
