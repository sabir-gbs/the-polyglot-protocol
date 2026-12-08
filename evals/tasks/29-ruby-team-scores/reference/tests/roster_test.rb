# frozen_string_literal: true

require 'stringio'
require_relative '../src/roster'

def check(input, expected)
  actual = Roster.report(StringIO.new(input))
  raise "for #{input.inspect}: got #{actual.inspect}" unless actual == expected
end

def rejects(input, number)
  Roster.report(StringIO.new(input))
  raise "accepted #{input.inspect}"
rescue Roster::InputError => e
  raise "wrong line for #{input.inspect}: #{e.message}" unless e.message.start_with?("line #{number}:")
end

check('', '')
check("red,ana,3\nblue,bo,5\nred,cy,4\n", "red 7 ana;cy\nblue 5 bo\n")
check("zulu,a,2\nalpha,b,2\n", "alpha 2 b\nzulu 2 a\n")
check("t,p,010\r\nt,p,08", "t 18 p\n")
rejects("t,p,1\n\nbad\n", 3)
rejects("t,p,-1\n", 1)
