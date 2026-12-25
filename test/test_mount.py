# -*- coding: utf-8 -*-
import bottle
from .tools import ServerTestBase, api
from bottle import response

class TestAppMounting(ServerTestBase):
    def setUp(self):
        ServerTestBase.setUp(self)
        self.subapp = bottle.Bottle()

        @self.subapp.route('/')
        @self.subapp.route('/test/<test>')
        def test(test='foo'):
            return test

    def test_mount_unicode_path_bug602(self):
        self.app.mount('/mount/', self.subapp)
        self.assertBody('äöü', '/mount/test/äöü')
        self.app.route('/route/<param>', callback=lambda param: param)
        self.assertBody('äöü', '/route/äöü')

    def test_mount_order_bug581(self):
        self.app.mount('/test/', self.subapp)

        # This should not match
        self.app.route('/<test:path>', callback=lambda test: test)

        self.assertStatus(200, '/test/')
        self.assertBody('foo', '/test/')

    def test_mount(self):
        self.app.mount('/test/', self.subapp)
        self.assertStatus(404, '/')
        self.assertStatus(404, '/test')
        self.assertStatus(200, '/test/')
        self.assertBody('foo', '/test/')
        self.assertStatus(200, '/test/test/bar')
        self.assertBody('bar', '/test/test/bar')

    def test_mount_meta(self):
        self.app.mount('/test/', self.subapp)
        self.assertEqual(
            self.subapp.config['_mount.prefix'], '/test/')
        self.assertEqual(
            self.subapp.config['_mount.app'], self.app)

    @api('0.9', '0.13')
    def test_no_slash_prefix(self):
        self.app.mount('/test', self.subapp)
        self.assertStatus(404, '/')
        self.assertStatus(200, '/test')
        self.assertBody('foo', '/test')
        self.assertStatus(200, '/test/')
        self.assertBody('foo', '/test/')
        self.assertStatus(200, '/test/test/bar')
        self.assertBody('bar', '/test/test/bar')

    def test_mount_no_plugins(self):
        def plugin(func):
            def wrapper(*a, **ka):
                return 'Plugin'
            return wrapper
        self.app.install(plugin)
        self.app.route('/foo', callback=lambda: 'baz')
        self.app.mount('/test/', self.subapp)
        self.assertBody('Plugin', '/foo')
        self.assertBody('foo', '/test/')

    def test_mount_wsgi(self):
        status = {}
        def app(environ, start_response):
            start_response('200 OK', [('X-Test', 'WSGI')])
            return 'WSGI ' + environ['PATH_INFO']
        self.app.mount('/test', app)
        self.assertStatus(200, '/test/')
        self.assertBody('WSGI /', '/test')
        self.assertBody('WSGI /', '/test/')
        self.assertHeader('X-Test', 'WSGI', '/test/')
        self.assertBody('WSGI /test/bar', '/test/test/bar')
            
    def test_mount_cookie(self):
        @self.subapp.route('/cookie')
        def test_cookie():
            response.set_cookie('a', 'a')
            response.set_cookie('b', 'b')
        self.app.mount('/test/', self.subapp)
        c = self.urlopen('/test/cookie')['header']['Set-Cookie']
        self.assertEqual(['a=a', 'b=b'], list(sorted(c.split(', '))))

    def test_mount_wsgi_ctype_bug(self):
        status = {}
        def app(environ, start_response):
            start_response('200 OK', [('Content-Type', 'test/test')])
            return 'WSGI ' + environ['PATH_INFO']
        self.app.mount('/test', app)
        self.assertHeader('Content-Type', 'test/test', '/test/')

    def test_mount_json_bug(self):
        @self.subapp.route('/json')
        def route():
            return {'a': 5}
        self.app.mount('/test/', self.subapp)
        self.assertHeader('Content-Type', 'application/json', '/test/json')

    def test_mount_get_url(self):
        @self.subapp.route('/test', name="test")
        def route():
            return bottle.url("test")

        self.app.mount('/test/', self.subapp)
        self.assertBody('/test/test', '/test/test')

    def test_mount_before_request_hook_auth_check(self):
        called = []

        @self.subapp.hook('before_request')
        def require_auth():
            if bottle.request.get_header('X-Auth') != 'valid':
                raise bottle.HTTPError(401, 'Unauthorized')

        @self.subapp.route('/users')
        def users():
            called.append('users')
            return 'secret-users'

        self.app.mount('/admin/', self.subapp)

        res = self.urlopen('/admin/users')
        self.assertEqual(401, res['code'])
        self.assertEqual([], called)

        res = self.urlopen('/admin/')
        self.assertEqual(401, res['code'])

        res = self.urlopen('/admin/users', env={'HTTP_X_AUTH': 'valid'})
        self.assertEqual(200, res['code'])
        self.assertEqual(b'secret-users', res['body'])
        self.assertEqual(['users'], called)

    def test_mount_after_request_hook_runs(self):
        seen_statuses = []

        @self.subapp.hook('after_request')
        def add_security_header():
            seen_statuses.append(response.status_code)
            response.headers['X-Child-After'] = 'yes'

        @self.subapp.route('/fail')
        def fail():
            bottle.abort(403, 'forbidden')

        @self.subapp.route('/resp')
        def resp():
            return bottle.HTTPResponse('ok', 200)

        self.app.mount('/sub/', self.subapp)

        self.assertHeader('X-Child-After', 'yes', '/sub/')
        self.assertHeader('X-Child-After', 'yes', '/sub/resp')
        res = self.urlopen('/sub/fail')
        self.assertEqual(403, res['code'])
        self.assertEqual('yes', res['header'].get('X-Child-After'))
        self.assertEqual([200, 200, 403], seen_statuses)

    def test_mount_after_request_runs_when_child_before_request_aborts(self):
        called = []

        @self.subapp.hook('before_request')
        def child_before():
            called.append('child_before')
            bottle.abort(401, 'denied')

        @self.subapp.hook('after_request')
        def child_after():
            called.append(('child_after', response.status_code))
            response.headers['X-Child-After'] = 'ran'

        @self.app.hook('after_request')
        def parent_after():
            called.append(('parent_after', response.status_code))

        self.app.mount('/sub/', self.subapp)

        res = self.urlopen('/sub/')
        self.assertEqual(401, res['code'])
        self.assertEqual('ran', res['header'].get('X-Child-After'))
        self.assertEqual(
            ['child_before', ('child_after', 401), ('parent_after', 401)],
            called,
        )

    def test_mount_nested_hooks_order_and_short_circuit(self):
        called = []
        mid = bottle.Bottle()
        leaf = bottle.Bottle()

        @self.app.hook('before_request')
        def root_before():
            called.append('root_before')

        @self.app.hook('after_request')
        def root_after():
            called.append('root_after')

        @mid.hook('before_request')
        def mid_before():
            called.append('mid_before')
            if bottle.request.get_header('X-Block-Mid') == '1':
                bottle.abort(401, 'mid blocked')

        @mid.hook('after_request')
        def mid_after():
            called.append('mid_after')

        @leaf.hook('before_request')
        def leaf_before():
            called.append('leaf_before')

        @leaf.hook('after_request')
        def leaf_after():
            called.append('leaf_after')

        @leaf.route('/item')
        def item():
            called.append('handler')
            return 'ok'

        mid.mount('/b/', leaf)
        self.app.mount('/a/', mid)

        self.assertBody('ok', '/a/b/item')
        self.assertEqual(
            ['root_before', 'mid_before', 'leaf_before', 'handler',
             'leaf_after', 'mid_after', 'root_after'],
            called,
        )

        called.clear()
        res = self.urlopen('/a/b/item', env={'HTTP_X_BLOCK_MID': '1'})
        self.assertEqual(401, res['code'])
        self.assertEqual(
            ['root_before', 'mid_before', 'mid_after', 'root_after'],
            called,
        )

    def test_mount_nested_after_request_runs_on_leaf_exception(self):
        called = []
        mid = bottle.Bottle()
        leaf = bottle.Bottle()

        @self.app.hook('after_request')
        def root_after():
            called.append('root_after')

        @mid.hook('after_request')
        def mid_after():
            called.append('mid_after')

        @leaf.hook('after_request')
        def leaf_after():
            called.append('leaf_after')
            raise RuntimeError('leaf cleanup failed')

        @leaf.route('/item')
        def item():
            return 'ok'

        mid.mount('/b/', leaf)
        self.app.mount('/a/', mid)

        res = self.urlopen('/a/b/item')
        self.assertEqual(500, res['code'])
        self.assertEqual(['leaf_after', 'mid_after', 'root_after'], called)

    def test_mount_hook_added_after_mount(self):
        self.app.mount('/sub/', self.subapp)

        @self.subapp.hook('before_request')
        def late_auth():
            bottle.abort(401, 'late auth')

        self.assertStatus(401, '/sub/')

    def test_mount_parent_route_does_not_run_child_hooks(self):
        called = []

        @self.app.hook('before_request')
        def parent_before():
            called.append('parent_before')

        @self.app.hook('after_request')
        def parent_after():
            called.append('parent_after')

        @self.subapp.hook('before_request')
        def child_before():
            called.append('child_before')
            bottle.abort(401, 'should not run')

        @self.subapp.hook('after_request')
        def child_after():
            called.append('child_after')

        @self.app.route('/public')
        def public():
            called.append('public')
            return 'public'

        self.app.mount('/admin/', self.subapp)

        self.assertBody('public', '/public')
        self.assertEqual(['parent_before', 'public', 'parent_after'], called)

    def test_mount_parent_hooks_run_for_child_routes(self):
        called = []

        @self.app.hook('before_request')
        def parent_before():
            called.append('parent_before')
            if bottle.request.get_header('X-Deny') == '1':
                bottle.abort(403, 'denied by parent')

        @self.app.hook('after_request')
        def parent_after():
            called.append('parent_after')
            response.headers['X-Parent'] = '1'

        self.app.mount('/sub/', self.subapp)

        res = self.urlopen('/sub/')
        self.assertEqual(200, res['code'])
        self.assertEqual('1', res['header'].get('X-Parent'))
        self.assertEqual(['parent_before', 'parent_after'], called)

        called.clear()
        res = self.urlopen('/sub/', env={'HTTP_X_DENY': '1'})
        self.assertEqual(403, res['code'])
        self.assertEqual(['parent_before', 'parent_after'], called)

    @api('0.9', '0.13')
    def test_mount_wsgi_fallback_hooks_parity(self):
        @self.subapp.hook('before_request')
        def require_auth():
            if bottle.request.get_header('X-Auth') != 'valid':
                bottle.abort(401, 'Unauthorized')

        @self.subapp.hook('after_request')
        def add_header():
            response.headers['X-Child-After'] = 'yes'

        self.app.mount('/admin', self.subapp)
        res = self.urlopen('/admin/')
        self.assertEqual(401, res['code'])
        self.assertEqual('yes', res['header'].get('X-Child-After'))
        res = self.urlopen('/admin/', env={'HTTP_X_AUTH': 'valid'})
        self.assertEqual(200, res['code'])
        self.assertEqual('yes', res['header'].get('X-Child-After'))


class TestAppMerging(ServerTestBase):
    def setUp(self):
        ServerTestBase.setUp(self)
        self.subapp = bottle.Bottle()
        @self.subapp.route('/')
        @self.subapp.route('/test/<test>')
        def test(test='foo'):
            return test

    def test_merge(self):
        self.app.merge(self.subapp)
        self.assertStatus(200, '/')
        self.assertBody('foo', '/')
        self.assertStatus(200, '/test/bar')
        self.assertBody('bar', '/test/bar')

    def test_merge_child_hooks_run(self):
        @self.subapp.hook('before_request')
        def require_auth():
            if bottle.request.get_header('X-Auth') != 'valid':
                bottle.abort(401, 'Unauthorized')

        @self.subapp.hook('after_request')
        def add_header():
            response.headers['X-Merged-After'] = 'yes'

        self.app.merge(self.subapp)
        res = self.urlopen('/test/bar')
        self.assertEqual(401, res['code'])
        self.assertEqual('yes', res['header'].get('X-Merged-After'))
        res = self.urlopen('/test/bar', env={'HTTP_X_AUTH': 'valid'})
        self.assertEqual(200, res['code'])
        self.assertEqual(b'bar', res['body'])
        self.assertEqual('yes', res['header'].get('X-Merged-After'))

    def test_merge_does_not_run_unrelated_mount_parent_hooks(self):
        other_host = bottle.Bottle()

        @other_host.hook('before_request')
        def other_before():
            bottle.abort(403, 'other host')

        @other_host.hook('after_request')
        def other_after():
            response.headers['X-Other-Host'] = '1'

        other_host.mount('/sub/', self.subapp)
        self.app.merge(self.subapp)

        res = self.urlopen('/sub/test/bar')
        self.assertEqual(200, res['code'])
        self.assertEqual(b'bar', res['body'])
        self.assertIsNone(res['header'].get('X-Other-Host'))
