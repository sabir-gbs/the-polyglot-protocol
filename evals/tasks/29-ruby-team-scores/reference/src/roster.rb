# frozen_string_literal: true

# Team score totals from `team,player,points` lines.
module Roster
  # A rejected input line; the message starts with its line number.
  class InputError < StandardError; end

  POINTS = /\A[0-9]+\z/
  PADDING = /\A[ \t]+|[ \t]+\z/

  # Build the report for all of +io+, or raise InputError for the first bad
  # line, so no partial report is ever returned. O(n log n) time, O(n) space.
  def self.report(io)
    teams = {}
    io.each_line.with_index(1) { |raw, number| add(teams, raw, number) }
    render(teams)
  end

  def self.add(teams, raw, number)
    line = decode(raw, number)
    return if line.empty?

    team, player, points = fields(line, number)
    entry = (teams[team] ||= { total: 0, players: {} })
    # String#to_i is always base ten; Integer() would read "010" as octal.
    entry[:total] += points.to_i
    entry[:players][player] = true
  end

  def self.decode(raw, number)
    line = raw.dup.force_encoding(Encoding::UTF_8)
    raise InputError, "line #{number}: not valid UTF-8" unless line.valid_encoding?

    line.delete_suffix("\n").delete_suffix("\r")
  end

  def self.fields(line, number)
    # The -1 limit keeps trailing empty fields, so "a,b,1," has four.
    parts = line.split(',', -1).map { |part| part.gsub(PADDING, '') }
    valid = parts.size == 3 && !parts[0].empty? && !parts[1].empty? && POINTS.match?(parts[2])
    raise InputError, "line #{number}: expected team,player,points" unless valid

    parts
  end

  def self.render(teams)
    ordered = teams.sort_by { |name, entry| [-entry[:total], name] }
    ordered.map { |name, entry| "#{name} #{entry[:total]} #{entry[:players].keys.sort.join(';')}\n" }.join
  end

  private_class_method :add, :decode, :fields, :render
end
