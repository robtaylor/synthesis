// Arithmetic that should end up as few, large sums. The reset makes the state known to a simulator.
module sums (
    input  logic               clk, rst_n, en,
    input  logic signed [7:0]  a, b, c, d,
    output logic signed [19:0] y,
    output logic        [7:0]  n,
    output logic signed [15:0] two, reused,
    output logic        [5:0]  cut
);
    logic signed [15:0] t, u;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            y <= '0;
            n <= '0;
        end else if (en) begin
            y <= y + a * b + c * d - 3 * a + 1;
            n <= n + 1;
        end
    assign t = a * b;
    assign two = t + c;
    assign u = c * d;
    assign reused = u - (u >>> 2);
    // The carry out of `x` is lost, so it can't merge into a wider sum.
    logic [3:0] x;
    assign x = a[3:0] + b[3:0];
    assign cut = x + c[3:0];
endmodule
