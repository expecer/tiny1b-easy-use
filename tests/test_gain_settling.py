"""Offline fixed-target checks. No device access."""
import unittest
from unittest.mock import Mock, patch
import tiny1b._gain as g


def samples(temp):
    return [[i*.5,temp,temp-.4,temp-1,temp+5] for i in range(11)]


class SettlingTest(unittest.TestCase):
    def test_check_every_distribution_column(self):
        base=samples(23)
        self.assertEqual(g.check_return(base,samples(30))['result'],'unconfirmed')
        self.assertEqual(g.check_return(base,samples(23.1))['result'],'consistent')
        hot=samples(23)
        hot[-1][-1]+=5
        self.assertEqual(g.check_return(base,hot)['result'],'unconfirmed')
        self.assertEqual(g.check_return(base,hot[-6:])['result'],'insufficient')
        self.assertEqual(g.check_return(base,[])['result'],'insufficient')

    @patch('tiny1b._gain.time.sleep')
    @patch('tiny1b._gain.sample')
    def test_sequence(self,sample,sleep):
        report=Mock()
        sample.side_effect=[samples(x) for x in (23,30,30,23,23,23)]
        d=Mock(error=False)
        d.checked_profile.side_effect=[g.INITIAL]*2+[g.LOW]*4+[g.INITIAL]*4
        g.run(d,report)
        self.assertEqual([c.args[0] for c in d.action.call_args_list],
                         ['low','shutter','high','shutter'])
        results=[c.kwargs['result'] for c in report.call_args_list if c.args[0]=='comparison']
        self.assertEqual(results,['unconfirmed']*2+['consistent']*3)

    @patch('tiny1b._gain.time.sleep')
    @patch('tiny1b._gain.sample',side_effect=[samples(23),TimeoutError()])
    def test_restore_after_failed_low_stream(self,*_):
        d=Mock(error=False)
        d.checked_profile.side_effect=[g.INITIAL]*2+[g.LOW]*2+[g.INITIAL]
        with self.assertRaises(TimeoutError):
            g.run(d,Mock())
        self.assertEqual([c.args[0] for c in d.action.call_args_list],['low','high'])
