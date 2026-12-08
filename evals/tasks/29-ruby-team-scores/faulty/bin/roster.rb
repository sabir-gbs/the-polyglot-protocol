#!/usr/bin/env ruby
# frozen_string_literal: true

require_relative '../src/roster'

$stdin.binmode
begin
  $stdout.write(Roster.report($stdin))
rescue Roster::InputError => e
  warn e.message
  exit 1
end
