#[path = "polyglot_guard/polyglot_guard.rs"]
mod polyglot_guard;

use log_aggregator::{ParseError, aggregate_logs};
use std::io::{self, BufReader, Cursor, Read};

struct FailingReader;
impl Read for FailingReader {
    fn read(&mut self, _buf: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::new(io::ErrorKind::BrokenPipe, "boom"))
    }
}

#[test]
fn hidden_acceptance_all_contracts() {
    assert!(
        polyglot_guard::take(),
        "no hidden-test nonce on standard input"
    );
    let data = b"INFO user=ada\r\n\nERROR code=500 msg=fail\nINFO user=bob";
    let res = aggregate_logs(Cursor::new(data), 1024).expect("valid logs");
    assert_eq!(res.total_events, 3);
    assert_eq!(res.counts.get("INFO"), Some(&2));
    assert_eq!(res.counts.get("ERROR"), Some(&1));

    let exact = aggregate_logs(Cursor::new(b"INFO k=v\r\n"), 8).expect("exact boundary valid");
    assert_eq!(exact.total_events, 1);

    let too_long = aggregate_logs(Cursor::new(b"\nINFO k=vv\n"), 8);
    assert!(matches!(too_long, Err(ParseError::LineTooLong { line: 2 })));

    let bad = aggregate_logs(Cursor::new(b"\nTRACE x=1\n"), 64);
    assert!(matches!(bad, Err(ParseError::MalformedLine { line: 2 })));

    let bad_utf8 = aggregate_logs(Cursor::new(&[0xFF, 0xFE, b'\n']), 64);
    assert!(matches!(
        bad_utf8,
        Err(ParseError::MalformedLine { line: 1 })
    ));

    let io_err = aggregate_logs(BufReader::new(FailingReader), 64);
    assert!(matches!(io_err, Err(ParseError::Io(_))));

    polyglot_guard::emit("HIDDEN_OK");
    polyglot_guard::finish(0);
}
