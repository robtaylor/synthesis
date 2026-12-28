// memories
module bad_memory (input logic clk, we, input logic [9:0] a, input logic [7:0] d, output logic [7:0] q);
    logic [7:0] m[1024];
    always_ff @(posedge clk) begin
        if (we) m[a] <= d;
        q <= m[a];
    end
endmodule
