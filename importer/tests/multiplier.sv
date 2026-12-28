// Stands in for mock-alu's multiplier, which ships as mapped gates.
module multiplier(input logic [63:0] a, b, output logic [127:0] o, input logic clk, rst);
    logic [63:0] a_q, b_q;
    always_ff @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        o <= a_q * b_q;
    end
endmodule
