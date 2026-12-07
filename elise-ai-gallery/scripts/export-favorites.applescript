-- Export favorited photos from Apple Photos (called by build.sh).
--
-- osascript export-favorites.applescript <dest folder> <album or ""> <fromY> <fromM> <fromD> <toY> <toM> <toD>
--
-- No album: every favorite taken from the start of the first day through the end of the last day.
-- With an album name (a top-level album): every favorite in that album, any date.
-- Exports the edited version of each photo (what you see in Photos), not the camera original.
-- Prints the number of items exported.

on makeDate(y, m, d)
	set dt to current date
	set day of dt to 1
	set year of dt to y
	set month of dt to m
	set day of dt to d
	set time of dt to 0
	return dt
end makeDate

on run argv
	set destPath to item 1 of argv
	set albumName to item 2 of argv
	set fromDate to makeDate((item 3 of argv) as integer, (item 4 of argv) as integer, (item 5 of argv) as integer)
	set toDate to (makeDate((item 6 of argv) as integer, (item 7 of argv) as integer, (item 8 of argv) as integer)) + (1 * days)
	set destFolder to (POSIX file destPath) as alias

	with timeout of 7200 seconds
		tell application "Photos"
			if albumName is "" then
				set candidates to (every media item whose favorite is true)
			else
				set candidates to (every media item of album albumName whose favorite is true)
			end if

			set picks to {}
			repeat with m in candidates
				if albumName is not "" then
					set end of picks to (contents of m)
				else
					set d to date of m
					if d >= fromDate and d < toDate then set end of picks to (contents of m)
				end if
			end repeat

			if (count of picks) > 0 then
				export picks to destFolder without using originals
			end if
			return (count of picks) as text
		end tell
	end timeout
end run
