# ---------------------------------------------------------
# AUDIT_AUCTION_ID_OVERLAP
# ---------------------------------------------------------

def audit_auction_id_overlap(auctions_by_database: dict[str, list]):

    sources_by_auction_id = {}

    for database_name, auctions in auctions_by_database.items():
        for auction in auctions:
            auction_id = auction["auction_id"]

            # Either gets the existing sources for this auction_id 
            # or creates a new empty dict.
            sources = sources_by_auction_id.setdefault(auction_id, {})

            # Populate the nested dictionary with the database name as the key
            # and the auction number as the value.
            sources[database_name] = auction["auction_number"]

    return {
        auction_id: sources
        for auction_id, sources in sorted(sources_by_auction_id.items())
        if len(sources) > 1
    }
