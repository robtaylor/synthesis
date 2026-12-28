// Extreme shifts, wide and one-bit values, and constant folding.
module widths (
    input  logic [99:0] w, x,
    input  logic [6:0]  n,
    input  logic signed [6:0] sn,
    input  logic signed [0:0] one,
    input  logic [15:0] bus,
    input  logic [3:0]  hi_lo,
    input  logic [0:7]  rev,
    output logic [99:0] sum, dif, sl, sr, prod,
    output logic [199:0] full,
    output logic signed [7:0] ext,
    output logic [3:0]  part_sel, down,
    output logic [15:0] ins,
    output logic [7:0]  revd, bw, mix,
    output logic        cmp, cmpc, same, big, tern
);
    assign sum = w + x + 100'd1;
    assign dif = w - x;
    assign sl = w << n;
    assign sr = $signed(w) >>> n;
    assign prod = w * x[3:0];
    assign full = w[60:0] * x[60:0];
    assign ext = one;
    assign part_sel = bus[{hi_lo[3:2], 2'b0} +: 4];
    assign down = bus[{hi_lo[3:2], 2'b11} -: 4];
    always_comb begin ins = bus; ins[hi_lo +: 4] = 4'hf; end
    assign revd = rev;
    assign bw = (rev & w[7:0]) | (~rev & x[7:0]);
    assign mix = -8'sd3 * $signed(rev) + (sn - 7'sd1);
    assign cmp = $signed(w) < $signed(x);
    assign cmpc = sn < -7'sd5;
    assign same = w == {100{1'b1}};
    assign big = n > 8'd200;
    assign tern = one ? (n == 0) : !(sn == 0);
endmodule
