"""Regression cases for user-supplied seed CSS and the job boundary."""
import json
import tempfile
import unittest
from pathlib import Path
from pic2gtk.core.models import emit, import_css, qualify, empty_border
from pic2gtk.storage.store import Store
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_storage import fixture

class InputTests(unittest.TestCase):
    def test_selectors_are_opaque_only_on_import(self):
        declarations = ' { border: 1px solid #3399ff; }'
        ref = import_css('CSS-NODE' + declarations, None)
        for selector in ('ABC', 'css', 'button.pic2gtk', 'button:hover', '#a .b:checked', 'button, entry', 'button[foo="bar"]', 'Café frame'):
            with self.subTest(selector=selector):
                self.assertEqual(import_css(selector + declarations, None), ref)
        self.assertTrue(qualify(emit(ref)))
        # User selectors are stripped before the strict production renderer/exporter.
        with self.assertRaises(ValueError):
            qualify(emit(ref).replace('button.pic2gtk', 'ABC'))

    def test_border_shorthand_and_longhands(self):
        expected = dict(width=1, color=[51, 153, 255, 255])
        for declarations in ('border: 1px solid #3399ff;', 'border: solid #39f 1px;',
                             'border: rgb(51, 153, 255) 1px solid;',
                             'border: rgba(51, 153, 255, 1) solid 1px;',
                             'border-width: 1px; border-style: solid; border-color: #3399ff;',
                             'border: 0; border-width: 1px; border-style: solid; border-color: #39f;'):
            with self.subTest(declarations=declarations):
                model = import_css('ABC { ' + declarations + ' }', None)
                self.assertEqual(model['border'], expected)
                self.assertEqual(import_css(emit(model), None), model)
                self.assertTrue(qualify(emit(model)))

    def test_border_alpha_and_none(self):
        for value in ('0.5px solid #39f8', '.5px solid #3399ff88', '.5px solid rgba(51, 153, 255, .533333)'):
            self.assertEqual(import_css('ABC { border: '+value+'; }', None)['border'],
                             dict(width=.5, color=[51, 153, 255, 136]))
        self.assertEqual(import_css('ABC { border: 1px solid red; }', None)['border'],
                         dict(width=1, color=[255, 0, 0, 255]))
        for declaration in ('border: none;', 'border: 0;', 'border: 0px solid #39f;',
                            'border: 1px solid #39f; border-style: none;',
                            'border-width: 2px; border-style: solid; border-color: #39f; border: none;'):
            self.assertEqual(import_css('ABC { '+declaration+' }', None)['border'], empty_border())

    def test_reject_unsupported_rule_and_values(self):
        for css in ('ABC { border: 1px solid #39f; } DEF { border: 0; }',
                    '@media x { ABC { border: 0; } }', '@import x; ABC { border: 0; }',
                    'ABC { border: 1px dashed #39f; }', 'ABC { border: 1px solid; }',
                    'ABC { border: solid #39f; }', 'ABC { border: -1px solid #39f; }',
                    'ABC { border: 17px solid #39f; }', 'ABC { border: 1px 2px solid #39f; }',
                    'ABC { border: 1px solid rgb(256,0,0); }', 'ABC { border: 1px solid rgba(0,0,0,2); }',
                    'ABC { border-top: 1px solid #39f; }', 'ABC { border-image: url(test.png); }',
                    'ABC { border: calc(1px) solid #39f; }', 'ABC { color: red; }',
                    'ABC { background-image: url(test.png); }'):
            with self.subTest(css=css), self.assertRaises(ValueError):
                import_css(css, None)

    def test_store_preserves_border_and_no_raw_selector(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d)/'memory.sqlite3', 'source-only')
            _, target = fixture()
            jid = store.create(png_bytes(target), 'input', 32, 1, 127,
                               dict(mode='source-only', manifest='test'),
                               seed_css='ABC { border: 1px solid #3399ff; }', remember=False)
            with store.tx() as c:
                conf = json.loads(c.execute('SELECT config FROM jobs WHERE id=?', (jid,)).fetchone()[0])
            self.assertEqual(conf['warm']['model']['border'], dict(width=1, color=[51,153,255,255]))
            self.assertNotIn('ABC', json.dumps(conf['warm']))
            self.assertEqual(conf['output_selector'],'ABC')
            self.assertIn('border-width: 1px;', emit(conf['warm']['model']))
            self.assertEqual(len(store.jobs()), 1)

