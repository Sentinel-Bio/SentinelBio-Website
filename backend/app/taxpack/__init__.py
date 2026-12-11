"""The tree pack: the whole tree of life as small static files that weak hardware can stream.

NCBI Taxonomy has ~2.7 million taxa. No browser should receive or draw all of them, so the tree is
pre-cut into a small *skeleton* (the top of the tree, with big groups left as collapsed stubs)
plus one *tile* per stub holding that group's whole subtree. The page loads the skeleton, then
fetches a tile only when its group is big enough on screen to be worth drawing.

    download.py  fetch NCBI's taxonomy dump (one 156 MB file)
    build.py     filter, compress, order, tile and write the pack (+ a name-search index)
"""
