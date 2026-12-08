# frozen_string_literal: true

require 'stringio'
require_relative '../src/roster'

actual = Roster.report(StringIO.new("red,ana,3\nblue,bo,5\nred,cy,4\n"))
raise "got #{actual.inspect}" unless actual == "red 7 ana;cy\nblue 5 bo\n"
