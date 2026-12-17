// Who drew each enacted map (user, 2026-12-17; trial first): the side with the final say, not whoever sketched it.
// A map left out here shows no label: one-seat states.
// Sources: Loyola Law School's All About Redistricting (each state's page), the Brennan Center (which party controlled the
// 2021-22 U.S. House maps) and NCSL (party control of legislatures, February 2021).
export type Maker = "R" | "D" | "I" | "B" | "C" | "N";
export interface MapMaker {
  who: Maker;
  note: string; // one sentence for the bubble
  short?: string; // added after the label
  plan?: string; date?: string; // a better name and date than the data file's
}
export const MAKER_LABEL: Record<Maker, string> = {
  R: "Republicans", D: "Democrats", I: "Independent commission", B: "Bipartisan", C: "Court",
  N: "Nonpartisan staff, passed by Republicans",
};

const m = (who: Maker, note: string, plan?: string, date?: string, short?: string): MapMaker => ({ who, note, plan, date, short });
const cong = (who: Maker, year: string, bill: string, date: string, note: string) => m(who, note, `${year} congressional plan (${bill})`, date);
const leg = (who: Maker, year: string, bill: string, date: string | undefined, note: string) => m(who, note, `${year} legislative plan (${bill})`, date);
const R = "Passed by the Republican legislature", D = "Passed by the Democratic legislature";
const RG = `${R} and signed by the Republican governor.`, DG = `${D} and signed by the Democratic governor.`;

// "ST/chamber"; "ST/leg": every statehouse chamber without its own entry; "ST/before": the U.S. House map used in 2024
const MAKERS: Record<string, MapMaker> = {
  "AK/leg": leg("I", "2022", "Redistricting Board", "2023-05-15", "Drawn by a five-member board of three Republicans and two members without a party."),
  "AL/congress": m("R", `${R} in 2023. A federal court replaced it for 2024; the Supreme Court let it be used in 2026 while the case continues.`,
    "2023 congressional plan (the legislature's map, back in use in 2026)", "2023"),
  "AL/before": m("C", "Drawn by a federal court's special master after the court rejected the legislature's maps."),
  "AL/leg": leg("R", "2021", "SB 1 and HB 2", "2021-11-04", RG),
  "AR/congress": cong("R", "2021", "HB 1982 and SB 743", "2021-10-13", `${R}; it became law without the Republican governor's signature.`),
  "AR/leg": leg("R", "2021", "Board of Apportionment", "2021-11-29", "Approved by the governor, secretary of state and attorney general, all Republicans."),
  "AZ/congress": cong("I", "2022", "Independent Redistricting Commission", "2022-01-18", "Adopted by the state's five-member independent commission, 3 to 2."),
  "AZ/leg": leg("I", "2022", "Independent Redistricting Commission", "2022-01-21", "Adopted by the state's five-member independent commission, 3 to 2."),
  "CA/congress": m("D", "Drawn by the Democratic legislature to replace the independent commission's map, in response to Texas's redraw. Voters approved it in November 2025.",
    undefined, "2025-11-04", "approved by voters"),
  "CA/before": m("I", "Adopted by the Citizens Redistricting Commission."),
  "CA/leg": leg("I", "2021", "Citizens Redistricting Commission", "2021-12-26", "Adopted by the Citizens Redistricting Commission."),
  "CO/congress": cong("I", "2021", "Independent Redistricting Commission", "2021-11-01", "Drawn by the state's independent commission and approved by the state supreme court."),
  "CO/leg": leg("I", "2021", "Independent Redistricting Commission", "2021-11-15", "Drawn by the state's independent commission and approved by the state supreme court."),
  "CT/congress": m("C", "Ordered by the state supreme court after the legislature and the backup commission both failed to agree on a map."),
  "CT/leg": m("B", "Adopted by a backup commission from both parties after the legislature missed its deadline."),
  "DE/leg": leg("D", "2021", "SB 199", "2021-11-02", `${DG} Amended in 2022.`),
  "FL/congress": m("R", "Proposed by the Republican governor and passed by the Republican legislature."),
  "FL/before": m("R", "Passed by the Republican legislature in the version the Republican governor proposed, after a veto of its first map.",
    "2022 congressional plan (SB 2-C)", "2022-04-22"),
  "FL/leg": m("R", `${R} and approved by the state supreme court.`),
  "GA/congress": cong("R", "2023", "SB 3EX", "2023-12-08", `${RG} It replaced their 2021 map, which a federal court had struck down.`),
  "GA/leg": leg("R", "2023", "SB 1EX and HB 1EX", "2023-12-08", `${RG} They replaced the 2021 maps, which a federal court had struck down.`),
  "HI/congress": m("B", "Adopted by a nine-member commission of political appointees."),
  "HI/leg": m("B", "Adopted by a nine-member commission of political appointees."),
  "IA/congress": cong("N", "2021", "SF 621", "2021-11-04", "Drawn by the legislature's nonpartisan staff; the Republican legislature rejected their first plan and passed their second."),
  "IA/leg": leg("N", "2021", "SF 621", "2021-11-04", "Drawn by the legislature's nonpartisan staff; the Republican legislature rejected their first plan and passed their second."),
  "ID/congress": cong("B", "2021", "Commission for Reapportionment", "2021-11-12", "Adopted by a six-member commission, half chosen by each party's leaders."),
  "ID/leg": leg("B", "2021", "Commission for Reapportionment", "2021-11-12", "Adopted by a six-member commission, half chosen by each party's leaders."),
  "IL/congress": cong("D", "2021", "HB 1291", "2021-11-23", DG),
  "IL/leg": leg("D", "2021", "SB 927", "2021-09-24", DG),
  "IN/congress": cong("R", "2021", "HB 1581", "2021-10-04", RG),
  "IN/leg": leg("R", "2021", "HB 1581", "2021-10-04", RG),
  "KS/congress": cong("R", "2022", "SB 355", "2022-02-09", `${R} over the Democratic governor's veto.`),
  "KS/leg": leg("R", "2022", "SB 563", "2022-04-15", `${R}, signed by the Democratic governor and approved by the state supreme court.`),
  "KY/congress": cong("R", "2022", "SB 3", "2022-01-20", `${R} over the Democratic governor's veto.`),
  "KY/senate": leg("R", "2022", "SB 2", "2022-01-21", `${R}; it became law without the Democratic governor's signature.`),
  "KY/house": leg("R", "2022", "HB 2", "2022-01-20", `${R} over the Democratic governor's veto.`),
  "LA/congress": m("R", `${RG} It replaced the 2024 map, which the Supreme Court had struck down.`, undefined, "2026-05-29"),
  "LA/before": m("R", `${RG} A court had struck down their 2022 map under the Voting Rights Act.`, undefined, "2024-01-22"),
  "LA/leg": leg("R", "2022", "SB 1 and HB 14", "2022-03-09", `${R}; they became law without the Democratic governor's signature.`),
  "MA/congress": m("D", `${D}, which had enough votes to override a veto, and signed by the Republican governor.`),
  "MA/leg": m("D", `${D}, which had enough votes to override a veto, and signed by the Republican governor.`),
  "MD/congress": cong("D", "2022", "SB 1012", "2022-04-04", `${D} after a court struck down its first map as a partisan gerrymander, and signed by the Republican governor.`),
  "MD/leg": leg("D", "2022", "SJR 2", "2022-02-01", `${D} in place of the Republican governor's proposal.`),
  "ME/congress": m("B", "Passed with votes from both parties; Maine requires two-thirds of each chamber."),
  "ME/leg": m("B", "Passed with votes from both parties; Maine requires two-thirds of each chamber."),
  "MI/congress": m("I", "Adopted by the Independent Citizens Redistricting Commission."),
  "MI/leg": m("I", "Drawn by the Independent Citizens Redistricting Commission after a federal court struck down several districts of its first map."),
  "MN/congress": cong("C", "2022", "state court panel", "2022-02-15", "Drawn by a panel of judges after the legislature missed its deadline; the legislature later made small changes."),
  "MN/leg": leg("C", "2022", "state court panel", "2022-02-15", "Drawn by a panel of judges after the legislature missed its deadline; the legislature later made small changes."),
  "MO/congress": cong("R", "2022", "HB 2909", "2022-05-18", `${RG} Voters rejected the map meant to replace it in November 2026.`),
  "MO/senate": leg("C", "2022", "Judicial Redistricting Commission", "2022-03-15", "Drawn by six state appeals judges after the commission of both parties missed its deadline."),
  "MO/house": leg("B", "2022", "House commission", "2022-01-19", "Adopted unanimously by a commission with equal numbers from both parties."),
  "MS/congress": cong("R", "2022", "HB 384", "2022-01-24", RG),
  "MS/leg": leg("R", "2022", "JR 202 and JR 1", "2022-03-31", `${R}. The legislature has since redrawn it, in 2025 and again in December 2026; this is the 2022 map.`),
  "MT/congress": cong("B", "2021", "Districting and Apportionment Commission", "2021-11-12", "Adopted by a commission of party leaders' appointees with a neutral chair."),
  "MT/leg": leg("B", "2023", "Districting and Apportionment Commission", "2023-02-22", "Adopted by a commission of party leaders' appointees with a neutral chair."),
  "NC/congress": m("R", `${R}. The governor can't veto maps in North Carolina.`),
  "NC/before": m("R", `${R}. The governor can't veto maps in North Carolina.`, "2023 congressional plan (SB 757)", "2023-10-25"),
  "NC/leg": m("R", `${R}. The governor can't veto maps in North Carolina.`),
  "ND/leg": leg("C", "2024", "federal court order", "2024-01-08", "Ordered by a federal court, which had struck down the Republican legislature's map."),
  "NE/congress": cong("R", "2021", "LB 1", "2021-09-30", "Passed by the legislature, officially nonpartisan but with a Republican majority, and signed by the Republican governor."),
  "NE/leg": leg("R", "2021", "LB 3", "2021-09-30", "Passed by the legislature, officially nonpartisan but with a Republican majority, and signed by the Republican governor."),
  "NH/congress": cong("C", "2022", "state supreme court", "2022-05-31", "Adopted by the state supreme court after the Republican governor vetoed the Republican legislature's maps."),
  "NH/leg": leg("R", "2022", "SB 240", "2022-05-06", RG),
  "NJ/congress": cong("B", "2021", "Redistricting Commission", "2021-12-22", "Adopted by a commission with equal numbers from both parties and a tiebreaking member."),
  "NJ/leg": leg("B", "2022", "Apportionment Commission", "2022-02-18", "Adopted by a commission with equal numbers from both parties."),
  "NM/congress": cong("D", "2021", "SB 1", "2021-12-17", `${DG} An advisory committee's proposals were changed substantially.`),
  "NM/senate": leg("D", "2022", "SB 2", "2022-01-06", `${DG} An advisory committee's proposals were changed substantially.`),
  "NM/house": leg("D", "2021", "HB 8", "2021-12-29", `${DG} An advisory committee's proposals were changed substantially.`),
  "NV/congress": cong("D", "2021", "SB 1", "2021-11-16", DG),
  "NV/leg": leg("D", "2021", "SB 1", "2021-11-16", DG),
  "NY/congress": m("D", `${D} after it rejected the redistricting commission's map, and signed by the Democratic governor.`),
  "NY/senate": m("C", "Drawn by a court's special master after the state's highest court struck down the Democratic legislature's map."),
  "NY/assembly": m("B", "Drawn by the state's redistricting commission and passed by the Democratic legislature."),
  "OH/congress": m("B", "Adopted unanimously by a commission of politicians from both parties.", undefined, "2025-10-31"),
  "OH/leg": leg("B", "2023", "Ohio Redistricting Commission", "2023-09-29", "Adopted unanimously by a commission of politicians from both parties."),
  "OH/before": m("R", "Adopted by the Republican majority on a commission of politicians, after the state supreme court struck down the legislature's map.",
    undefined, "2022-03-02"),
  "OK/congress": cong("R", "2021", "HB 1002", "2021-11-22", RG),
  "OK/leg": leg("R", "2021", "SB 1066 and HB 1198", "2021-05-13", RG),
  "OR/congress": cong("D", "2021", "SB 881", "2021-09-27", DG),
  "OR/leg": leg("D", "2021", "SB 882", "2021-09-27", DG),
  "PA/congress": m("C", "Chosen by the state supreme court after the Democratic governor vetoed the Republican legislature's map."),
  "PA/leg": m("B", "Adopted 4 to 1 by a commission of two leaders from each party and a chair."),
  "RI/congress": cong("D", "2022", "S 2162 and H 7323", "2022-02-16", DG),
  "RI/leg": leg("D", "2022", "S 2162 and H 7323", "2022-02-16", DG),
  "SC/congress": cong("R", "2022", "S 865", "2022-01-26", RG),
  "SC/senate": leg("R", "2021", "H 4493", "2021-12-10", RG),
  "SC/house": leg("R", "2022", "S 1024", "2022-06-17", `${RG} It changed their 2021 map to settle a lawsuit.`),
  "SD/leg": leg("R", "2021", "HB 1001", "2021-11-10", RG),
  "TN/congress": m("R", RG, "2026 congressional plan (HB 7003)", "2026-05-07"),
  "TN/before": m("R", RG, "2022 congressional plan (SB 781)", "2022-02-06"),
  "TN/senate": leg("R", "2022", "SB 780", "2022-02-06", RG),
  "TN/house": leg("R", "2022", "HB 1035", "2022-02-06", RG),
  "TX/congress": m("R", RG, undefined, "2025-08-29"),
  "TX/before": m("R", RG, "2021 congressional plan (SB 6)", "2021-10-25"),
  "TX/leg": m("R", RG),
  "UT/congress": m("C", "Chosen by a state court, which had struck down the Republican legislature's maps.", undefined, "2025-11-10"),
  "UT/before": m("R", `${RG} An advisory commission's proposals were ignored.`, "2021 congressional plan (HB 2004)", "2021-11-12"),
  "UT/leg": leg("R", "2021", "SB 2006 and HB 2005", "2021-11-16", `${RG} An advisory commission's proposals were ignored.`),
  "VA/congress": cong("C", "2021", "state supreme court", "2021-12-28", "Issued by the state supreme court after a commission of both parties failed to agree."),
  "VA/leg": leg("C", "2021", "state supreme court", "2021-12-28", "Issued by the state supreme court after a commission of both parties failed to agree."),
  "WA/congress": m("B", "Drawn by a commission of both parties' appointees; the legislature made small changes by a two-thirds vote."),
  "WA/leg": m("C", "Ordered by a federal court after it struck down the commission's map under the Voting Rights Act."),
  "WI/congress": m("C", "Chosen by the state supreme court, which picked the Democratic governor's proposal after a veto of the Republican legislature's map."),
  "WI/leg": m("B", "The Democratic governor's map, passed by the Republican legislature after the state supreme court struck down the old one."),
  "WV/congress": cong("R", "2021", "SB 3033", "2021-10-22", RG),
  "WV/leg": leg("R", "2021", "SB 3034 and HB 301", "2021-10-22", RG),
  "WY/leg": leg("R", "2022", "HB 100", "2022-03-25", `${R}; it became law without the Republican governor's signature.`),
};

export function mapMaker(state: string, chamber: string, before: boolean): (MapMaker & { label: string }) | null {
  const e = before ? MAKERS[`${state}/before`] : MAKERS[`${state}/${chamber}`] ?? (chamber === "congress" ? undefined : MAKERS[`${state}/leg`]);
  return e ? { ...e, label: MAKER_LABEL[e.who] + (e.short ? `, ${e.short}` : "") } : null;
}
